DO $$ BEGIN
  EXECUTE format('CREATE ROLE family_os LOGIN PASSWORD %L', trim(pg_read_file('/run/secrets/db_password')));
END $$;
CREATE DATABASE family_os OWNER family_os;
CREATE DATABASE family_os_test OWNER family_os;
