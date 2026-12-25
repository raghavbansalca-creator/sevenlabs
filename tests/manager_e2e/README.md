# End-to-end test for the office manager bot

For a local test site only. It deletes and recreates its own test data, so never point it at a real site.

What it needs: a local site with `frappe`, `erpnext` and `office_customizations` installed and set up, a web
server and a background worker running, and in the site's `site_config.json`:

```
"slv_telegram_api_base": "http://127.0.0.1:8081"
```

Run:

```
python tests/manager_e2e/fake_telegram.py /tmp/tg_calls.jsonl &
E2E_SITE=slv.test E2E_SITES_PATH=/path/to/bench/sites E2E_TELEGRAM_LOG=/tmp/tg_calls.jsonl \\
  /path/to/bench/env/bin/python tests/manager_e2e/run_e2e.py
```

Every incoming message is posted to the public webhook as Guest with Telegram's secret header. The stand-in
server on port 8081 records what the bot sends. The script prints one line per check and the total.
