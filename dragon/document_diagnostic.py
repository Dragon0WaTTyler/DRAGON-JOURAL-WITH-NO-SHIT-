"""Exact two-URL, one-attempt scope atop the existing transactional pilot ledger."""
from dragon.pilot_request_ledger import PilotRequestError, PilotRequestLedger, MAX_RESPONSE_BYTES
from datetime import datetime, timezone

URLS = frozenset({
    'https://www.courdescomptes.ma/wp-content/uploads/2026/07/RELF-2024-VD.pdf',
    'https://www.courdescomptes.ma/wp-content/uploads/2026/07/Synthese-RELF-2024-FR-VD.pdf',
})

class DocumentLedger(PilotRequestLedger):
    def reserve(self, url, method='GET'):
        if method != 'GET' or url not in URLS:
            raise PilotRequestError('DIAGNOSTIC_SCOPE_FORBIDDEN')
        with self._connect() as db:
            db.execute('BEGIN IMMEDIATE')
            count, used, first = db.execute('SELECT count(*), coalesce(sum(coalesce(actual,reserved)),0), min(started) FROM requests').fetchone()
            if count >= 2 or db.execute('SELECT 1 FROM requests WHERE url=?', (url,)).fetchone():
                raise PilotRequestError('DIAGNOSTIC_REQUEST_LIMIT')
            now = datetime.now(timezone.utc)
            if first and not 0 <= (now - datetime.fromisoformat(first)).total_seconds() < 1800:
                raise PilotRequestError('WINDOW_EXPIRED')
            allowance = min(MAX_RESPONSE_BYTES, 20_000_000 - used)
            if allowance <= 0:
                raise PilotRequestError('BYTE_LIMIT')
            cursor = db.execute('INSERT INTO requests(url,started,reserved,status) VALUES(?,?,?,?)', (url,now.isoformat(),allowance,'STARTED'))
            db.execute('COMMIT')
            return cursor.lastrowid, allowance
