package main

import (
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
		r.Body = http.MaxBytesReader(w, r.Body, 3000000)
		proxy.ServeHTTP(w, r)
	})
	s := http.Server{Addr: addr, Handler: handler, ReadTimeout: 15 * time.Second, WriteTimeout: 60 * time.Second, IdleTimeout: 60 * time.Second}
	log.Fatal(s.ListenAndServe())
}
