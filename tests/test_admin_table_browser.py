import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

from templates.admin.admin import admin_bp
import templates.admin.admin as admin_module


class AdminTableBrowserTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / 'admin-table-test.db'
        connection = sqlite3.connect(self.database_path)
        try:
            connection.execute('CREATE TABLE sample_records (id INTEGER, name TEXT)')
            connection.executemany(
                'INSERT INTO sample_records (id, name) VALUES (?, ?)',
                [(1, 'First'), (2, 'Second')],
            )
            connection.commit()
        finally:
            connection.close()

        template_folder = Path(__file__).resolve().parents[1] / 'templates'
        app = Flask(__name__, template_folder=str(template_folder))
        app.secret_key = 'test-secret'
        app.register_blueprint(admin_bp)
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session['admin_authenticated'] = True

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_table_page_renders_pagination_summary(self):
        with patch.object(admin_module.main_db, 'get_db', self._get_database_connection):
            response = self.client.get('/admin/table/curyent.db/sample_records?limit=1')

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Showing 1-1 of 2', response.data)
        self.assertIn(b'First', response.data)

    def _get_database_connection(self):
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection


if __name__ == '__main__':
    unittest.main()