# syntax=docker/dockerfile:1

FROM golang:1.24-alpine AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/gymlog .

FROM alpine:3.21
RUN apk add --no-cache ca-certificates \
    && addgroup -S gymlog \
    && adduser -S -G gymlog gymlog
WORKDIR /app
COPY --from=build /out/gymlog /app/gymlog
ENV PORT=8000
EXPOSE 8000
USER gymlog
ENTRYPOINT ["/app/gymlog"]
CMD ["serve"]
