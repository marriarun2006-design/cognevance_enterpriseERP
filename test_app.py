import unittest
from werkzeug.security import generate_password_hash

from app import app, db, User, Employee, Inventory


class AppTestCase(unittest.TestCase):
    def setUp(self):
        app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        self.client = app.test_client()
        with app.app_context():
            db.drop_all()
            db.create_all()

    def tearDown(self):
        with app.app_context():
            db.drop_all()

    def register_and_login(self, email="test@example.com", password="password123", role="employee"):
        with app.app_context():
            db.session.add(User(name="Test User", email=email, role=role, password_hash=generate_password_hash(password)))
            db.session.commit()
        return self.client.post('/login', data={'email': email, 'password': password}, follow_redirects=False)

    def test_health(self):
        response = self.client.get('/health')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['status'], 'healthy')

    def test_database_health(self):
        response = self.client.get('/health/db')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['database'], 'connected')

    def test_registration_and_login(self):
        response = self.client.post('/register', data={'name': 'Test User', 'email': 'test@example.com', 'password': 'password123'}, follow_redirects=False)
        self.assertEqual(response.status_code, 302)
        response = self.client.post('/login', data={'email': 'test@example.com', 'password': 'password123'}, follow_redirects=False)
        self.assertEqual(response.status_code, 302)
        with app.app_context():
            user = db.session.query(User).filter_by(email='test@example.com').first()
            self.assertEqual(user.role, 'employee')

    def test_dashboard_requires_login(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 302)

    def test_employee_role_cannot_access_admin_routes(self):
        self.register_and_login(role="employee")
        self.assertEqual(self.client.get('/employees').status_code, 403)

    def test_admin_can_manage_employees_and_inventory(self):
        self.register_and_login(email="admin@example.com", role="admin")
        employee_response = self.client.post('/employees', data={'name': 'Alice', 'department': 'Engineering', 'position': 'Developer', 'salary': '50000', 'email': 'alice@example.com'})
        inventory_response = self.client.post('/inventory', data={'name': 'Laptop', 'sku': 'LAP-001', 'quantity': '5', 'price': '75000'})
        self.assertEqual(employee_response.status_code, 200)
        self.assertEqual(inventory_response.status_code, 200)
        with app.app_context():
            self.assertEqual(db.session.query(Employee).filter_by(name='Alice').count(), 1)
            self.assertEqual(db.session.query(Inventory).filter_by(sku='LAP-001').count(), 1)


if __name__ == '__main__':
    unittest.main()
