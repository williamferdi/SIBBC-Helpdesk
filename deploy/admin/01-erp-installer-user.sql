-- TEMPORARY MariaDB account used only by `bench new-site` for erp.sibbc.org.
-- Root on this server authenticates by unix socket, so Frappe cannot log in as root
-- with a password. This account can only manage the database `erpservicedesk`
-- (exact name, no `_` or `%`, see ~/helpdesk-admin/05-installer-user.sql for why),
-- so it cannot touch sibbcs_erp, sibbcs_test or helpdesksite.
--
-- Run (as an admin with sudo):
--   read -s -p "Pick a temporary installer password: " PW; echo
--   sed "s/<CHANGE_ME>/$PW/" ~/helpdesk-admin/erp/01-erp-installer-user.sql | sudo mariadb; unset PW
-- Then run `bench new-site` (see README) and type the same password at its prompt.
-- Drop the account right afterwards:
--   sudo mariadb -e "DROP USER 'erp_installer'@'localhost'"

CREATE USER 'erp_installer'@'localhost' IDENTIFIED BY '<CHANGE_ME>';
GRANT ALL PRIVILEGES ON `erpservicedesk`.* TO 'erp_installer'@'localhost' WITH GRANT OPTION;
GRANT CREATE USER, RELOAD ON *.* TO 'erp_installer'@'localhost';
