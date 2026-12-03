import os
import time
import secrets
from sqlalchemy import Column, String

from database_api import Session, BaseEntity


DECODE_JWT_TOKEN = os.getenv('DECODE_JWT_TOKEN')
GOOGLE_CLIENT_ID = os.getenv('GOOGLE_CLIENT_ID')

RESET_TOKEN_MINUTES = int(os.environ.get('RESET_TOKEN_MINUTES', 60))
REGISTRATION_TOKEN_MINUTES = int(os.environ.get('REGISTRATION_TOKEN_MINUTES', 7 * 24 * 60))
ACCESS_TOKEN_MINUTES = int(os.environ.get('ACCESS_TOKEN_MINUTES', 15))
REFRESH_TOKEN_DAYS = int(os.environ.get('REFRESH_TOKEN_DAYS', 30))
REFRESH_COOKIE_NAME = os.environ.get('REFRESH_COOKIE_NAME', 'refresh_token')
# Per quanto una sessione revocata resta a DB come lapide per il reuse
# detection: abbastanza da coprire il replay di un token appena rubato, non
# tanto da far crescere la tabella senza motivo.
REFRESH_TOMBSTONE_DAYS = int(os.environ.get('REFRESH_TOMBSTONE_DAYS', 7))
# Finestra entro cui il refresh appena ruotato e' ancora spendibile. Serve al
# caso normale di due schede aperte: entrambe scoprono l'access token scaduto e
# chiamano /refresh con lo stesso cookie: la seconda arriva con un token gia'
# ruotato senza che nessuno abbia rubato niente.
REFRESH_GRACE_SECONDS = int(os.environ.get('REFRESH_GRACE_SECONDS', 30))


class User(BaseEntity):
  __abstract__ = True

  password = Column(String)
  pass_token = Column(String)
  email = Column(String, unique=True, nullable=False)


def get_user_by_email(email: str) -> User:
  sub_class = User.__subclasses__()[0]
  with Session() as session:
    return session.query(sub_class).filter(sub_class.email == email).first()


def create_pass_token(minutes: int) -> str:
  return f'{int(time.time()) + minutes * 60}_{secrets.token_urlsafe(32)}'


def is_pass_token_valid(pass_token: str) -> bool:
  if not isinstance(pass_token, str):
    return False
  expires_at, _, secret = pass_token.partition('_')
  return bool(secret) and expires_at.isascii() and expires_at.isdigit() and int(expires_at) > time.time()


def get_user_by_pass_token(pass_token: str) -> User:
  if not is_pass_token_valid(pass_token):
    return None
  sub_class = User.__subclasses__()[0]
  with Session() as session:
    return session.query(sub_class).filter(sub_class.pass_token == pass_token).first()
