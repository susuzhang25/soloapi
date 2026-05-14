"""SQLite database manager helpers."""

import sqlite3
import json
import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any, Tuple
from contextlib import contextmanager


class DatabaseManager:
    """DatabaseManager implementation."""

    def __init__(self, db_path: str = "api_gateway.db"):
        self.db_path = db_path
        self._init_connection()

    def _init_connection(self):
        """ init connection helper."""
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")

    def close(self):
        """close helper."""
        if self.conn:
            self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    # ==================== Provider Operations ====================

    def get_providers(
        self,
        enabled_only: bool = True,
        app_type: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """get providers helper."""
        query = "SELECT * FROM providers WHERE 1=1"
        params = []

        if enabled_only:
            query += " AND is_enabled = 1"
        if app_type:
            query += " AND app_type = ?"
            params.append(app_type)

        query += " ORDER BY priority, sort_index"

        cursor = self.conn.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]

    def get_provider(self, provider_id: str) -> Optional[Dict[str, Any]]:
        """get provider helper."""
        cursor = self.conn.execute(
            "SELECT * FROM providers WHERE id = ?",
            (provider_id,)
        )
        row = cursor.fetchone()
        return dict(row) if row else None

    def add_provider(self, provider_data: Dict[str, Any]) -> str:
        """add provider helper."""
        provider_id = provider_data.get('id', secrets.token_hex(16))

        fields = []
        values = []
        for key, value in provider_data.items():
            if key != 'id':
                fields.append(key)
                values.append(value)

        placeholders = ', '.join(['?'] * len(values))
        fields_str = ', '.join(fields)

        self.conn.execute(
            f"INSERT INTO providers (id, {fields_str}) VALUES (?, {placeholders})",
            [provider_id] + values
        )
        self.conn.commit()

        return provider_id

    def update_provider(self, provider_id: str, updates: Dict[str, Any]) -> bool:
        """update provider helper."""
        if not updates:
            return False

        fields = []
        values = []
        for key, value in updates.items():
            fields.append(f"{key} = ?")
            values.append(value)

        values.append(provider_id)
        fields_str = ', '.join(fields)

        cursor = self.conn.execute(
            f"UPDATE providers SET {fields_str}, updated_at = strftime('%s', 'now') WHERE id = ?",
            values
        )
        self.conn.commit()

        return cursor.rowcount > 0

    def set_current_provider(self, provider_id: str, app_type: str) -> bool:
        """set current provider helper."""
        # SQLite database manager helpers.
        self.conn.execute(
            "UPDATE providers SET is_current = 0 WHERE app_type = ?",
            (app_type,)
        )
        # SQLite database manager helpers.
        cursor = self.conn.execute(
            "UPDATE providers SET is_current = 1 WHERE id = ?",
            (provider_id,)
        )
        self.conn.commit()
        return cursor.rowcount > 0

    # ==================== Request Logging ====================

    def log_request(self, log_data: Dict[str, Any]) -> int:
        """log request helper."""
        request_id = log_data.get('request_id', secrets.token_hex(16))

        # SQLite database manager helpers.
        try:
            input_cost = float(log_data.get('input_cost_usd', '0'))
            output_cost = float(log_data.get('output_cost_usd', '0'))
            total_cost = str(input_cost + output_cost)
        except:
            total_cost = '0'

        cursor = self.conn.execute('''
            INSERT INTO request_logs (
                request_id, provider_id, endpoint_id, api_key_id,
                app_type, model, request_model,
                input_tokens, output_tokens,
                input_cost_usd, output_cost_usd, total_cost_usd,
                latency_ms, first_token_ms, status_code,
                error_message, is_streaming, client_ip, session_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            request_id,
            log_data.get('provider_id'),
            log_data.get('endpoint_id'),
            log_data.get('api_key_id'),
            log_data.get('app_type'),
            log_data.get('model'),
            log_data.get('request_model'),
            log_data.get('input_tokens', 0),
            log_data.get('output_tokens', 0),
            log_data.get('input_cost_usd', '0'),
            log_data.get('output_cost_usd', '0'),
            total_cost,
            log_data.get('latency_ms'),
            log_data.get('first_token_ms'),
            log_data.get('status_code', 200),
            log_data.get('error_message'),
            log_data.get('is_streaming', False),
            log_data.get('client_ip'),
            log_data.get('session_id')
        ))
        self.conn.commit()
        return cursor.lastrowid

    def get_request_stats(
        self,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        provider_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """get request stats helper."""
        query = '''
            SELECT
                COUNT(*) as total_requests,
                SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END) as success_count,
                SUM(CASE WHEN status_code != 200 THEN 1 ELSE 0 END) as error_count,
                SUM(input_tokens) as total_input_tokens,
                SUM(output_tokens) as total_output_tokens,
                AVG(latency_ms) as avg_latency,
                SUM(CAST(total_cost_usd AS REAL)) as total_cost
            FROM request_logs
            WHERE 1=1
        '''
        params = []

        if start_time:
            query += " AND created_at >= ?"
            params.append(start_time)
        if end_time:
            query += " AND created_at <= ?"
            params.append(end_time)
        if provider_id:
            query += " AND provider_id = ?"
            params.append(provider_id)

        cursor = self.conn.execute(query, params)
        row = cursor.fetchone()

        return {
            'total_requests': row[0] or 0,
            'success_count': row[1] or 0,
            'error_count': row[2] or 0,
            'total_input_tokens': row[3] or 0,
            'total_output_tokens': row[4] or 0,
            'avg_latency_ms': round(row[5] or 0, 2),
            'total_cost_usd': round(row[6] or 0, 4)
        }

    # ==================== Health Monitoring ====================

    def update_provider_health(
        self,
        provider_id: str,
        success: bool,
        response_time_ms: Optional[int] = None,
        error_message: Optional[str] = None
    ):
        """update provider health helper."""
        now = int(datetime.now().timestamp())

        # SQLite database manager helpers.
        cursor = self.conn.execute(
            "SELECT * FROM provider_health WHERE provider_id = ?",
            (provider_id,)
        )
        existing = cursor.fetchone()

        if existing:
            data = dict(existing)
            if success:
                new_consecutive = 0
                new_total_success = data.get('total_success', 0) + 1
                last_success = now
                last_failure = data.get('last_failure_at')
            else:
                new_consecutive = data.get('consecutive_failures', 0) + 1
                new_total_success = data.get('total_success', 0)
                last_success = data.get('last_success_at')
                last_failure = now

            total_requests = data.get('total_success', 0) + data.get('total_failures', 0) + 1
            failure_rate = (data.get('total_failures', 0) + (0 if success else 1)) / total_requests

            self.conn.execute('''
                UPDATE provider_health SET
                    is_healthy = ?,
                    status = ?,
                    consecutive_failures = ?,
                    total_success = ?,
                    total_failures = ?,
                    failure_rate = ?,
                    last_response_time_ms = ?,
                    last_success_at = ?,
                    last_failure_at = ?,
                    last_check_at = ?,
                    updated_at = ?
                WHERE provider_id = ?
            ''', (
                success,
                'healthy' if success else ('degraded' if new_consecutive < 3 else 'unhealthy'),
                new_consecutive,
                new_total_success,
                data.get('total_failures', 0) + (0 if success else 1),
                failure_rate,
                response_time_ms,
                last_success,
                last_failure,
                now,
                now,
                provider_id
            ))
        else:
            self.conn.execute('''
                INSERT INTO provider_health (
                    provider_id, is_healthy, status, consecutive_failures,
                    total_success, total_failures, failure_rate,
                    last_response_time_ms, last_success_at, last_failure_at,
                    last_check_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                provider_id,
                success,
                'healthy' if success else 'degraded',
                0 if success else 1,
                1 if success else 0,
                0 if success else 1,
                0.0 if success else 1.0,
                response_time_ms,
                now if success else None,
                now if not success else None,
                now,
                now
            ))

        self.conn.commit()

    def get_unhealthy_providers(self) -> List[Dict[str, Any]]:
        """get unhealthy providers helper."""
        cursor = self.conn.execute('''
            SELECT ph.*, p.name, p.base_url
            FROM provider_health ph
            JOIN providers p ON ph.provider_id = p.id
            WHERE ph.is_healthy = 0
            ORDER BY ph.consecutive_failures DESC
        ''')
        return [dict(row) for row in cursor.fetchall()]

    # ==================== Usage Statistics ====================

    def rollup_usage(self, date: str, hour: Optional[int] = None):
        """rollup usage helper."""
        # SQLite database manager helpers.
        pass

    def get_usage_by_day(
        self,
        days: int = 7,
        provider_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """get usage by day helper."""
        query = '''
            SELECT
                date,
                SUM(request_count) as requests,
                SUM(input_tokens) as input_tokens,
                SUM(output_tokens) as output_tokens,
                SUM(CAST(total_cost_usd AS REAL)) as cost,
                AVG(avg_latency_ms) as avg_latency
            FROM usage_daily_rollups
            WHERE date >= date('now', '-{} days')
        '''.format(days)

        params = []
        if provider_id:
            query += " AND provider_id = ?"
            params.append(provider_id)

        query += " GROUP BY date ORDER BY date"

        cursor = self.conn.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]

    # ==================== Settings ====================

    def get_setting(self, key: str, default: Any = None) -> Any:
        """get setting helper."""
        cursor = self.conn.execute(
            "SELECT value FROM settings WHERE key = ?",
            (key,)
        )
        row = cursor.fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str, description: str = ""):
        """set setting helper."""
        self.conn.execute('''
            INSERT OR REPLACE INTO settings (key, value, description, updated_at)
            VALUES (?, ?, ?, strftime('%s', 'now'))
        ''', (key, value, description))
        self.conn.commit()

    # ==================== Backup ====================

    def backup_config(self, config_type: str, reason: str = ""):
        """backup config helper."""
        if config_type == 'providers':
            cursor = self.conn.execute("SELECT * FROM providers")
            data = [dict(row) for row in cursor.fetchall()]
        elif config_type == 'settings':
            cursor = self.conn.execute("SELECT * FROM settings")
            data = [dict(row) for row in cursor.fetchall()]
        else:
            return

        self.conn.execute('''
            INSERT INTO config_backups (config_type, config_data, reason)
            VALUES (?, ?, ?)
        ''', (config_type, json.dumps(data), reason))
        self.conn.commit()


# ==================== Example Usage ====================

if __name__ == "__main__":
    # SQLite database manager helpers.
    with DatabaseManager() as db:
        # SQLite database manager helpers.
        providers = db.get_providers()
        print(f"Total providers: {len(providers)}")
        for p in providers:
            print(f"  - {p['name']} ({p['provider_type']})")

        # SQLite database manager helpers.
        log_id = db.log_request({
            'provider_id': 'openai-official',
            'model': 'gpt-4o',
            'input_tokens': 100,
            'output_tokens': 200,
            'latency_ms': 500,
            'status_code': 200
        })
        print(f"\nLogged request: {log_id}")

        # SQLite database manager helpers.
        stats = db.get_request_stats()
        print(f"\nRequest stats:")
        print(f"  Total: {stats['total_requests']}")
        print(f"  Cost: ${stats['total_cost_usd']}")
