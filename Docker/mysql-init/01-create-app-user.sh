#!/bin/bash
# Runs once, the first time the MySQL container starts with an empty data volume.
# Creates the pipeline user from DB_USER / DB_PASSWORD (set in docker-compose.yml,
# optionally overridden in Docker/.env) with access to the three project schemas.
# Avoid single quotes in DB_PASSWORD.
set -euo pipefail

mysql --protocol=socket -uroot -p"${MYSQL_ROOT_PASSWORD}" <<SQL
CREATE USER IF NOT EXISTS '${DB_USER}'@'%' IDENTIFIED BY '${DB_PASSWORD}';
GRANT ALL PRIVILEGES ON \`churn_dw\`.*      TO '${DB_USER}'@'%';
GRANT ALL PRIVILEGES ON \`churn_staging\`.* TO '${DB_USER}'@'%';
GRANT ALL PRIVILEGES ON \`churn_oltp\`.*    TO '${DB_USER}'@'%';
FLUSH PRIVILEGES;
SQL

echo "Created MySQL user '${DB_USER}' with access to churn_dw, churn_staging and churn_oltp"
