# The web server: the website, the setup program for printer PCs, and the way to the API.
# Build it from the main folder: docker build -f web/Dockerfile --build-arg SERVER=https://... .

FROM node:24-alpine AS website
WORKDIR /web
ENV NEXT_TELEMETRY_DISABLED=1
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./
RUN npm run build

FROM mcr.microsoft.com/dotnet/sdk:10.0 AS setup-program
RUN apt-get update && apt-get install -y --no-install-recommends nsis && rm -rf /var/lib/apt/lists/*
WORKDIR /windows
COPY windows ./
# The address that the program connects to is part of it.
ARG SERVER
RUN sh build.sh "$SERVER"

FROM caddy:2-alpine
COPY --from=website /web/out /srv
COPY --from=setup-program /windows/dist/CloudPrintingSetup.exe /srv/download/
