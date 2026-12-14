package main

import (
	"fmt"
	"io"
	"log"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"sync"
	"time"
)

// Reuse the proxy's response copy buffers across bursts.
type responseBuffers struct{ sync.Pool }

func (b *responseBuffers) Get() []byte {
	if v := b.Pool.Get(); v != nil {
		return v.([]byte)
	}
	return make([]byte, 32*1024)
}

func (b *responseBuffers) Put(v []byte) { b.Pool.Put(v) }

func main() {
	u, _ := url.Parse("http://127.0.0.1:8099")
	proxy := httputil.NewSingleHostReverseProxy(u)
	// Keep analytics bursts from opening thousands of simultaneous backend sockets.
	analytics := httputil.NewSingleHostReverseProxy(u)
	analytics.BufferPool = &responseBuffers{}
	analytics.Transport = &http.Transport{MaxConnsPerHost: 96, MaxIdleConnsPerHost: 96, IdleConnTimeout: 15 * time.Second, ResponseHeaderTimeout: 30 * time.Second}
	actions := analytics
	if os.Getenv("IQ_ACTION_POOL") == "1" {
		actionURL, _ := url.Parse("http://127.0.0.1:8098")
		actions = httputil.NewSingleHostReverseProxy(actionURL)
		actions.Transport = analytics.Transport.(*http.Transport).Clone()
		actions.BufferPool = &responseBuffers{}
	}
	addr := os.Getenv("LISTEN")
	if addr == "" {
		addr = "127.0.0.1:8111"
	}
	handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; object-src 'none'")
		if r.Method != "GET" && r.Method != "POST" {
			http.Error(w, "Method", 405)
			return
		}
		if r.URL.Path == "/workspace-stream" && r.Method == "GET" {
			live(w, r)
			return
		}
		r.Body = http.MaxBytesReader(w, r.Body, 3000000)
		if r.URL.Path == "/command" || r.URL.Path == "/revenue" {
			if r.Method == http.MethodPost {
				actions.ServeHTTP(w, r)
				return
			}
			analytics.ServeHTTP(w, r)
			return
		}
		proxy.ServeHTTP(w, r)
	})
	s := http.Server{Addr: addr, Handler: handler, ReadTimeout: 15 * time.Second, WriteTimeout: 60 * time.Second, IdleTimeout: 60 * time.Second}
	log.Fatal(s.ListenAndServe())
}

// The gateway holds the SSE connection. Python workers only answer short
// authenticated revision reads. Reconnect before the gateway write deadline.
func live(w http.ResponseWriter, r *http.Request) {
	client := http.Client{Timeout: 4 * time.Second}
	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("X-Accel-Buffering", "no")
	ticker := time.NewTicker(4 * time.Second)
	defer ticker.Stop()
	for i := 0; i < 11; i++ {
		req, _ := http.NewRequestWithContext(r.Context(), "GET", "http://127.0.0.1:8099/live-revision", nil)
		req.Host = r.Host
		for _, k := range []string{"Cookie", "Authorization", "Sec-Fetch-Site"} {
			req.Header.Set(k, r.Header.Get(k))
		}
		resp, err := client.Do(req)
		if err != nil {
			return
		}
		raw, err := io.ReadAll(io.LimitReader(resp.Body, 512))
		resp.Body.Close()
		if err != nil || resp.StatusCode != 200 {
			fmt.Fprint(w, "event: unavailable\ndata: {}\n\n")
			return
		}
		if _, err = fmt.Fprintf(w, "retry: 2000\ndata: %s\n\n", raw); err != nil {
			return
		}
		if http.NewResponseController(w).Flush() != nil {
			return
		}
		select {
		case <-r.Context().Done():
			return
		case <-ticker.C:
		}
	}
}
