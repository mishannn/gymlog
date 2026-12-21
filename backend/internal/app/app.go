package app

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"gymlog/internal/catalog"
	"gymlog/internal/config"
	"gymlog/internal/database"
	"gymlog/internal/exercises"
	"gymlog/internal/httpapi"
	"gymlog/internal/services"
)

func Main() {
	args := os.Args[1:]
	command := "serve"
	if len(args) > 0 {
		command = args[0]
	}
	if command == "version" {
		fmt.Println("gymlog-api 0.1.0")
		return
	}
	settings := config.Load()
	db, err := database.Open(settings)
	if err != nil {
		log.Fatal(err)
	}
	defer db.Close()
	ctx := context.Background()
	switch command {
	case "serve":
		if err := database.Migrate(ctx, db); err != nil {
			log.Fatalf("schema: %v", err)
		}
		port := os.Getenv("PORT")
		if port == "" {
			port = "8000"
		}
		host := os.Getenv("HOST")
		if host == "" {
			host = "0.0.0.0"
		}
		addr := host + ":" + port
		svcs := services.New(db, settings)
		server := &http.Server{
			Addr:              addr,
			Handler:           httpapi.New(svcs).Router(),
			ReadHeaderTimeout: 15 * time.Second,
		}
		sigCtx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
		defer stop()
		go func() {
			<-sigCtx.Done()
			shutdownCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
			defer cancel()
			_ = server.Shutdown(shutdownCtx)
		}()
		log.Printf("gymlog-api listening on %s", addr)
		if err := server.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Fatal(err)
		}
	case "migrate", "schema":
		if err := database.Migrate(ctx, db); err != nil {
			log.Fatalf("schema: %v", err)
		}
		fmt.Println("Database schema is up to date.")
	case "seed", "seed-catalog":
		if err := database.Migrate(ctx, db); err != nil {
			log.Fatalf("schema: %v", err)
		}
		if err := runSeed(ctx, db, args[1:]); err != nil {
			log.Fatal(err)
		}
	case "provision-clients", "provision":
		if err := database.Migrate(ctx, db); err != nil {
			log.Fatal(err)
		}
		base := settings.BaseURL()
		if len(args) > 1 && args[1] != "" {
			base = args[1]
		}
		svcs := services.New(db, settings)
		resources, clients, links, err := svcs.OAuth.ProvisionClients(ctx, base)
		if err != nil {
			log.Fatal(err)
		}
		fmt.Printf("Provisioned %d resources, %d clients and %d links for %s.\n", resources, clients, links, base)
	default:
		log.Fatalf("unknown command %q", command)
	}
}

func runSeed(ctx context.Context, db *database.DB, args []string) error {
	var dataset []catalog.ExerciseData
	if len(args) > 0 && args[0] != "" {
		raw, err := os.ReadFile(args[0])
		if err != nil {
			return err
		}
		if err := json.Unmarshal(raw, &dataset); err != nil {
			return err
		}
	} else {
		var err error
		dataset, err = catalog.LoadDatasetCatalog()
		if err != nil {
			return err
		}
	}
	if len(dataset) < 1000 {
		return fmt.Errorf("unexpected catalog: %d exercises", len(dataset))
	}
	var stats map[string]int
	err := db.InTx(ctx, func(store *database.Store) error {
		var e error
		stats, e = exercises.New(store).SeedDataset(ctx, dataset)
		return e
	})
	if err != nil {
		return err
	}
	fmt.Printf("Seeded %d exercises, %d aliases, %d secondary groups in %d batches.\n",
		stats["exercises"], stats["aliases"], stats["secondary"], stats["chunks"])
	return nil
}
