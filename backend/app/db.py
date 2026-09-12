import os
from pathlib import Path
from sqlalchemy import URL, create_engine
from sqlalchemy.orm import sessionmaker


def make_engine():
    password = Path(os.getenv('DB_PASSWORD_FILE', '/run/secrets/db_password')).read_text().strip()
    url = URL.create('postgresql+psycopg', username='family_os', password=password,
                     host=os.getenv('DB_HOST', 'db'), database=os.getenv('DB_NAME', 'family_os'))
    return create_engine(url, pool_pre_ping=True, hide_parameters=True,
                         connect_args={'connect_timeout': 5})


engine = make_engine()
Session = sessionmaker(engine, expire_on_commit=False)
