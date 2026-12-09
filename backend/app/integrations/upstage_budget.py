"""Durable, single-host budget for synthetic Solar chat requests."""
from contextlib import closing
from decimal import Decimal
from pathlib import Path
import sqlite3

from contracts.mapping_review import SOLAR_PREVIEW


# Conservative research guard rates with VAT, expressed in nanodollars per token.
RATE = {SOLAR_PREVIEW: (11, 44), 'solar-mini4-260922': (110, 440), 'solar-pro4-260806': (330, 1320)}
# Reserve and account at regular VAT-inclusive prices, even during promotions.
RATE.update({'solar-mini-4-5': (110, 440), 'solar-mini-4-5-261203': (110, 440)})
NANODOLLARS = 10**9
PROMPT_OVERHEAD = 1024


class SolarChatBudget:
    def __init__(self, path: Path, limit: Decimal):
        self.path = path
        self.limit = int(limit * NANODOLLARS)

    def reserve(self, request):
        rates = RATE.get(request.model)
        if request.capability != 'chat' or rates is None or not request.max_output_tokens:
            return False
        maximum = rates[0] * (request.input_bytes + PROMPT_OVERHEAD) + rates[1] * request.max_output_tokens
        with closing(sqlite3.connect(self.path, timeout=3)) as connection, connection:
            connection.execute('BEGIN IMMEDIATE')
            connection.execute('''CREATE TABLE IF NOT EXISTS solar_usage (
                request_id TEXT PRIMARY KEY, model TEXT NOT NULL, reserved INTEGER NOT NULL,
                charged INTEGER NOT NULL, input_tokens INTEGER, output_tokens INTEGER, outcome TEXT NOT NULL
            )''')
            used, overrun = connection.execute('SELECT COALESCE(SUM(charged), 0), '
                'COALESCE(MAX(charged > reserved), 0) FROM solar_usage').fetchone()
            if overrun or used + maximum > self.limit:
                return False
            connection.execute('INSERT INTO solar_usage VALUES (?, ?, ?, ?, NULL, NULL, ?)',
                               (request.request_id, request.model, maximum, maximum, 'RESERVED'))
        return True

    def complete(self, request, usage, outcome):
        inputs = usage.input_tokens if usage else None
        outputs = usage.output_tokens if usage else None
        metered = None
        if inputs is not None and outputs is not None and inputs > 0:
            input_rate, output_rate = RATE[request.model]
            metered = inputs * input_rate + outputs * output_rate
        with closing(sqlite3.connect(self.path, timeout=3)) as connection, connection:
            connection.execute('''UPDATE solar_usage SET input_tokens = ?, output_tokens = ?, outcome = ?,
                charged = CASE WHEN ? = 'RECEIVED' THEN COALESCE(?, reserved)
                    ELSE MAX(reserved, COALESCE(?, reserved)) END WHERE request_id = ?''',
                (inputs, outputs, outcome, outcome, metered, metered, request.request_id))
