-- Run with psql as postgres, once; passwords set interactively, not in Git.
CREATE ROLE lab_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
\password lab_app
CREATE DATABASE lab_db OWNER lab_app;
REVOKE CONNECT ON DATABASE lab_db FROM PUBLIC;
GRANT CONNECT ON DATABASE lab_db TO lab_app;
\connect lab_db
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
