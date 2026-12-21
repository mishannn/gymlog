SQLC_VERSION ?= v1.29.0

.PHONY: build run test vet fmt generate migrate seed provision-clients

build:
	go build -o bin/gymlog .

run:
	go run . serve

test:
	go test -count=1 ./...

vet:
	go vet ./...

fmt:
	gofmt -w .

# Install sqlc once: go install github.com/sqlc-dev/sqlc/cmd/sqlc@$(SQLC_VERSION)
generate:
	sqlc generate

migrate:
	go run . migrate

seed:
	go run . seed

provision-clients:
	go run . provision-clients
