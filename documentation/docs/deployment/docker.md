# Docker Deployment

Deploy dgbit using Docker and docker-compose.

## Prerequisites

- Docker 20.10+
- Docker Compose 2.0+
- 2GB+ RAM available

## Quick Start

```bash
# Clone repository
git clone https://github.com/cryptuon/dgbit.git
cd dgbit

# Configure environment
cp dgbit-api/.env.example dgbit-api/.env
nano dgbit-api/.env  # Edit with your settings

# Build and start the API and backtest worker
docker compose up -d --build --pull never

# Check status
docker-compose ps
```

## Services

The docker-compose.yml defines these services:

| Service | Description | Port |
|---------|-------------|------|
| `api` | FastAPI REST API | 8000 |
| `backtest-worker` | Background job processor | - |
| `ui` | Vue 3 frontend | 3000 |
| `data-service` | Market data provider | - |

## Configuration

### Environment Variables

Create a `.env` file or set environment variables:

```env
# Required for live trading
BYBIT_API_KEY=your_api_key
BYBIT_API_SECRET=your_api_secret
BYBIT_TESTNET=true

# Application settings
ENVIRONMENT=production
LOG_LEVEL=INFO
```

### Locally Tagged Images

The root `docker-compose.yml` starts the API and backtest worker by default. The UI and data service are available through the `full` profile.

To keep a versioned local image for updates and rollbacks, save this override as `compose.local.yaml` next to the root Compose file.

```yaml
services:
  api:
    image: "dgbit-api:${DGBIT_IMAGE_TAG:?Set DGBIT_IMAGE_TAG to a local image tag}"
    pull_policy: never
  backtest-worker:
    image: "dgbit-api:${DGBIT_IMAGE_TAG:?Set DGBIT_IMAGE_TAG to a local image tag}"
    pull_policy: never
  data-service:
    image: "dgbit-api:${DGBIT_IMAGE_TAG:?Set DGBIT_IMAGE_TAG to a local image tag}"
    pull_policy: never
  ui:
    image: "dgbit-ui:${DGBIT_IMAGE_TAG:?Set DGBIT_IMAGE_TAG to a local image tag}"
    pull_policy: never
```

From the repository root, build and start the default services. Record the tag for later use.

```bash
export DGBIT_IMAGE_TAG=$(git rev-parse --short HEAD)
docker build --target production -t "dgbit-api:$DGBIT_IMAGE_TAG" .
docker compose -f docker-compose.yml -f compose.local.yaml up -d --no-build
```

To include the dashboard and data service, build the UI development image that serves on port 3000.

```bash
docker build --target development -t "dgbit-ui:$DGBIT_IMAGE_TAG" dgbit-ui
docker compose -f docker-compose.yml -f compose.local.yaml --profile full up -d --no-build
```

## Building Images

### Build All Services

```bash
docker-compose build
```

### Build Specific Service

```bash
docker-compose build api
```

### Build with No Cache

```bash
docker-compose build --no-cache
```

## Running Services

### Start All Services

```bash
docker-compose up -d
```

### Start Specific Services

```bash
# API only
docker-compose up -d api

# API + worker
docker-compose up -d api backtest-worker
```

### Start with Full Stack

```bash
docker compose --profile full up -d --build --pull never
```

This includes the UI and data-service.

## Viewing Logs

### All Services

```bash
docker-compose logs -f
```

### Specific Service

```bash
docker-compose logs -f api
```

### Last N Lines

```bash
docker-compose logs --tail=100 api
```

## Stopping Services

### Stop All

```bash
docker-compose down
```

### Stop and Remove Volumes

```bash
docker-compose down -v
```

### Stop Specific Service

```bash
docker-compose stop api
```

## Scaling Workers

Scale the backtest worker for more throughput:

```bash
docker-compose up -d --scale backtest-worker=3
```

## Volumes

Data persistence is handled through Docker volumes:

| Volume | Purpose |
|--------|---------|
| `dgbit-db` | SQLite database |
| `dgbit-reports` | Backtest HTML reports |
| `dgbit-logs` | Application logs |
| `dgbit-ipc` | NNG IPC sockets |

### Backup Volumes

```bash
# Backup database
docker run --rm -v dgbit-db:/data -v $(pwd):/backup alpine \
    tar cvf /backup/dgbit-db-backup.tar /data

# Restore
docker run --rm -v dgbit-db:/data -v $(pwd):/backup alpine \
    tar xvf /backup/dgbit-db-backup.tar -C /
```

## Health Checks

The API service includes health checks:

```bash
# Check container health
docker-compose ps

# Manual health check
curl http://localhost:8000/api/health
```

## Troubleshooting

### Container Won't Start

```bash
# Check logs
docker-compose logs api

# Check container status
docker-compose ps -a

# Inspect container
docker inspect dgbit-api
```

### Port Already in Use

```bash
# Find process using port
lsof -i :8000

# Use different port
docker-compose up -d -e API_PORT=8001
```

### Out of Memory

```bash
# Check memory usage
docker stats

# Limit memory per container
# In docker-compose.yml:
services:
  api:
    deploy:
      resources:
        limits:
          memory: 1G
```

### Permissions Issues

```bash
# Fix volume permissions
docker-compose down
sudo chown -R $(id -u):$(id -g) ./data
docker-compose up -d
```

## Production Recommendations

1. **Use secrets management** - Don't put API keys in docker-compose.yml
2. **Enable TLS** - Use a reverse proxy (nginx, traefik)
3. **Set resource limits** - Prevent runaway containers
4. **Configure logging** - Ship logs to central system
5. **Regular backups** - Backup volumes regularly

### Example API-Only Compose File

Build and tag the API image using the [local build commands above](#locally-tagged-images). Keep `DGBIT_IMAGE_TAG` set when starting this Compose example.

```yaml
services:
  api:
    image: "dgbit-api:${DGBIT_IMAGE_TAG:?Set DGBIT_IMAGE_TAG to a local image tag}"
    pull_policy: never
    ports:
      - "127.0.0.1:8000:8000"
    restart: always
    deploy:
      resources:
        limits:
          cpus: '2'
          memory: 2G
    environment:
      - ENVIRONMENT=production
      - LOG_LEVEL=WARNING
    logging:
      driver: json-file
      options:
        max-size: "10m"
        max-file: "3"
```

## Next Steps

- [Production Guide](production.md) - Full production setup
- [Monitoring](monitoring.md) - Set up monitoring
