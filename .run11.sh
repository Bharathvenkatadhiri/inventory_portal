sudo -n service postgresql start >/dev/null 2>&1
cd /mnt/c/Users/bhara/inventory_portal && venv/bin/python -m pytest -q -p no:warnings jobs jobwork purchase inventory mrp production sales organizations printouts 2>&1 | grep -E "^E  |FAILED|ERROR|passed|failed" | tail -40
