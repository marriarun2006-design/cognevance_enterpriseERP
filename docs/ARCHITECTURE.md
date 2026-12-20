# Architecture

## Layers
- Presentation: Jinja2 templates + CSS
- Application: Flask routes and authorization decorators
- Data: SQLAlchemy models
- Database: SQLite for development; PostgreSQL/MySQL recommended for production

## Modules
Authentication -> Dashboard -> Employees / Inventory / Sales / Finance -> Analytics.

## Security improvements for production
- HTTPS
- Secure, HttpOnly and SameSite cookies
- CSRF protection
- Rate limiting
- Strong secret management
- Database backups
- Audit logging
- Principle of least privilege
