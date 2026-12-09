#!/bin/bash
# Tạo 2 database (tutor, planner), mỗi database 2 role:
#   <svc>_owner: sở hữu bảng, chạy migration
#   <svc>_app:   runtime, KHÔNG superuser, KHÔNG BYPASSRLS
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<-SQL
  CREATE ROLE tutor_owner LOGIN PASSWORD '${TUTOR_DB_OWNER_PASSWORD}';
  CREATE ROLE tutor_app LOGIN PASSWORD '${TUTOR_DB_APP_PASSWORD}' NOSUPERUSER NOBYPASSRLS;
  CREATE ROLE planner_owner LOGIN PASSWORD '${PLANNER_DB_OWNER_PASSWORD}';
  CREATE ROLE planner_app LOGIN PASSWORD '${PLANNER_DB_APP_PASSWORD}' NOSUPERUSER NOBYPASSRLS;
  CREATE DATABASE tutor OWNER tutor_owner;
  CREATE DATABASE planner OWNER planner_owner;
  REVOKE ALL ON DATABASE tutor FROM PUBLIC;
  REVOKE ALL ON DATABASE planner FROM PUBLIC;
  GRANT CONNECT ON DATABASE tutor TO tutor_app;
  GRANT CONNECT ON DATABASE planner TO planner_app;
SQL
for svc in tutor planner; do
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$svc" <<-SQL
  REVOKE ALL ON SCHEMA public FROM PUBLIC;
  ALTER SCHEMA public OWNER TO ${svc}_owner;
  GRANT USAGE ON SCHEMA public TO ${svc}_app;
  ALTER DEFAULT PRIVILEGES FOR ROLE ${svc}_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ${svc}_app;
  ALTER DEFAULT PRIVILEGES FOR ROLE ${svc}_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO ${svc}_app;
SQL
done
