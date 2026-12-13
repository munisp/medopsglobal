package main

import (
	"fmt"
	"io"
	"log"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"time"
)

func main() {
	u, _ := url.Parse("http://127.0.0.1:8099")
	proxy := httputil.NewSingleHostReverseProxy(u)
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
