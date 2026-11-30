-- Permissions in the `market` database. Runs as the admin login.
-- {app} and {reader} are replaced with the login names from .env.

-- Nobody creates objects in the default "public" schema; everything has a named home.
REVOKE ALL ON SCHEMA public FROM PUBLIC;

-- The reader may look at (SELECT) everything in our three schemas...
GRANT USAGE ON SCHEMA raw, analytics, scratch TO {reader};
GRANT SELECT ON ALL TABLES IN SCHEMA raw, analytics, scratch TO {reader};

-- ...including tables and views the app creates later (otherwise new tables would be invisible).
ALTER DEFAULT PRIVILEGES FOR ROLE {app} IN SCHEMA raw, analytics, scratch
    GRANT SELECT ON TABLES TO {reader};

-- No INSERT / UPDATE / DELETE / CREATE is granted to the reader anywhere.
