
FROM maven:3.9.11-eclipse-temurin-25 AS build
WORKDIR /src
COPY src/backend/auth/pom.xml ./
# Retry transient repository throttling and server errors during dependency prefetch.
# Maven 3.9.11's Resolver retries at most three times; persistent failures remain fatal.
# BuildKit cache mount keeps ~/.m2 warm across builds, mirroring the gateway
# module cache; the resolver retry flags below stay authoritative for cold fetches.
RUN --mount=type=cache,target=/root/.m2,id=voice-m2,sharing=locked mvn -B \
    -Daether.connector.http.retryHandler.count=3 \
    -Daether.connector.http.retryHandler.serviceUnavailable=429,500,502,503,504 \
    dependency:go-offline
COPY protos /protos
COPY src/backend/auth/src ./src
ARG VOICE_SOURCE_SHA
RUN printf '%s' "$VOICE_SOURCE_SHA" > src/main/resources/voice-build-source.sha
RUN --mount=type=cache,target=/root/.m2,id=voice-m2,sharing=locked mvn -B package -DskipTests

FROM eclipse-temurin:25-jre
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*
RUN adduser --system --uid 65532 nonroot
USER nonroot
WORKDIR /
COPY --from=build /src/target/auth-0.1.0-SNAPSHOT.jar /auth.jar
EXPOSE 8080 9090
ENV SERVER_PORT=8080
ENTRYPOINT ["java", "-jar", "/auth.jar"]
