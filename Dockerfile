FROM rust:1-slim AS build
WORKDIR /app
COPY Cargo.toml Cargo.lock ./
# Compile d'abord les dépendances, pour les garder en cache
RUN mkdir src && echo 'fn main() {}' > src/main.rs && cargo build --release --locked && rm -r src
COPY src src
COPY web web
RUN touch src/main.rs && cargo build --release --locked

FROM debian:stable-slim
COPY --from=build /app/target/release/hue-color-sync /usr/local/bin/hue-color-sync
ENV BIND_ADDR=0.0.0.0:8080 HUE_CONFIG_FILE=/config/hue_config.json
EXPOSE 8080
VOLUME /config
CMD ["hue-color-sync"]
