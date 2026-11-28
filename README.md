# Liminal

Liminal is a local EVE Online wormhole intelligence app built from public combat data.

With Docker and Docker Compose running, start the app from this repository.

~~~sh
docker compose up --build
~~~

Open [Liminal](http://localhost:3000). On the first start, the app imports historical combat archives and builds residency history before enabling search.

Docker keeps PostgreSQL in the named `liminal_postgres_data` volume. A normal Compose stop and restart reuses the existing data. Use `.env.example` as the template for local port and database settings.
