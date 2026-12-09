import time
import hashlib
from datetime import datetime, timedelta, timezone
from flask import request
from sqlalchemy import Column, String, Integer, BigInteger, UniqueConstraint, and_, delete, or_, select, update
from sqlalchemy.dialects import postgresql, sqlite

from database_api import Session, BaseEntity


WINDOW_SECONDS = 3600
LOGIN_MAX_ATTEMPTS_PER_IP = 30
LOCK_FREE_ATTEMPTS = 5
LOCK_BASE_SECONDS = 60
LOCK_MAX_SECONDS = 3600
LOCK_MEMORY_SECONDS = 86400
LOGIN_IP_SCOPE = 'login-ip'
LOGIN_ACCOUNT_SCOPE = 'login-account'
INDEX_ELEMENTS = ['scope', 'ip', 'bucket_start']
TOO_MANY_MESSAGE = 'Troppi tentativi, riprova più tardi'


class BaseRateLimitCounter(BaseEntity):
  __abstract__ = True
  __table_args__ = (UniqueConstraint(*INDEX_ELEMENTS, name='uq_rate_limit_counter_scope_ip_bucket'),)

  scope = Column(String, nullable=False)
  ip = Column(String, nullable=False)
  bucket_start = Column(BigInteger, nullable=False)
  attempts = Column(Integer, nullable=False, default=0)


def client_ip() -> str:
  # Cloudflare imposta questo header all'ingresso. X-Forwarded-For puo' invece
  # contenere valori forniti dal client e non va usato come identita' attendibile.
  return request.headers.get('CF-Connecting-IP', '').strip() or request.remote_addr or 'unknown'


def account_key(account) -> str:
  return hashlib.sha256(str(account).strip().lower().encode()).hexdigest()


def login_key(account) -> str:
  # Il blocco e' per nome utente + IP: chi conosce solo il nome utente non puo'
  # tenere fuori il titolare dal suo IP. Il prefisso e' l'hash del nome utente, cosi'
  # lo sblocco da amministratore li toglie tutti con un solo LIKE.
  return f'{account_key(account)}:{client_ip()}'


def lock_seconds(attempts: int) -> int:
  if attempts < LOCK_FREE_ATTEMPTS:
    return 0
  return min(LOCK_BASE_SECONDS * 2 ** (attempts - LOCK_FREE_ATTEMPTS), LOCK_MAX_SECONDS)


def build_rate_limit(counter_model, session_factory=Session):
  table = counter_model.__table__

  def _bucket_start() -> int:
    return int(time.time()) // WINDOW_SECONDS * WINDOW_SECONDS

  def _row(scope: str, key: str, bucket_start: int):
    return and_(table.c.scope == scope, table.c.ip == key, table.c.bucket_start == bucket_start)

  def _upsert(session, scope: str, key: str, bucket_start: int, increment: int):
    dialect = sqlite if session.get_bind().dialect.name == 'sqlite' else postgresql
    statement = dialect.insert(table).values(
      scope=scope, ip=key, bucket_start=bucket_start, attempts=increment, updated_at=_now()
    )
    statement = statement.on_conflict_do_update(
      index_elements=INDEX_ELEMENTS, set_={'attempts': table.c.attempts + increment}
    ).returning(table.c.attempts, table.c.updated_at)
    return session.execute(statement).one()

  def _cleanup(session):
    if int(time.time()) % WINDOW_SECONDS >= 10:
      return
    expired_window = and_(table.c.bucket_start > 0, table.c.bucket_start < _bucket_start() - WINDOW_SECONDS)
    expired_lock = and_(table.c.bucket_start == 0, table.c.updated_at < _now() - timedelta(seconds=LOCK_MEMORY_SECONDS))
    session.execute(delete(table).where(or_(expired_window, expired_lock)))

  def _locked(attempts: int, updated_at: datetime) -> bool:
    elapsed = (_now() - _aware(updated_at)).total_seconds()
    return lock_seconds(attempts) > 0 and elapsed < lock_seconds(attempts)

  def rate_limited(ip: str, scope: str, max_attempts: int) -> bool:
    with session_factory() as session:
      attempts = _upsert(session, scope, ip, _bucket_start(), 1).attempts
      _cleanup(session)
      session.commit()
    return attempts > max_attempts

  def too_many_requests(scope: str, max_per_ip: int, account=None, max_per_account: int = None) -> bool:
    if rate_limited(client_ip(), scope, max_per_ip):
      return True
    return account is not None and rate_limited(account_key(account), f'{scope}-account', max_per_account)

  def login_blocked(account) -> bool:
    key = login_key(account)
    with session_factory() as session:
      query = select(table.c.attempts, table.c.updated_at).where(_row(LOGIN_ACCOUNT_SCOPE, key, 0))
      current = session.execute(query).first()
      if current and _locked(current.attempts, current.updated_at):
        return True

    if rate_limited(client_ip(), LOGIN_IP_SCOPE, LOGIN_MAX_ATTEMPTS_PER_IP):
      return True

    # Il tentativo si conta prima di verificare la password: contandolo dopo, una
    # raffica di richieste parallele passerebbe tutta il controllo. L'upsert a
    # incremento zero blocca la riga, cosi' su Postgres le richieste fanno la fila.
    with session_factory() as session:
      current = _upsert(session, LOGIN_ACCOUNT_SCOPE, key, 0, 0)
      if _locked(current.attempts, current.updated_at):
        session.commit()
        return True

      expired = (_now() - _aware(current.updated_at)).total_seconds() > LOCK_MEMORY_SECONDS
      session.execute(
        update(table)
        .where(_row(LOGIN_ACCOUNT_SCOPE, key, 0))
        .values(attempts=1 if expired else current.attempts + 1, updated_at=_now())
      )
      session.commit()
    return False

  def login_succeeded(account):
    with session_factory() as session:
      session.execute(delete(table).where(_row(LOGIN_ACCOUNT_SCOPE, login_key(account), 0)))
      session.commit()
    with session_factory() as session:
      session.execute(
        update(table)
        .where(_row(LOGIN_IP_SCOPE, client_ip(), _bucket_start()), table.c.attempts > 0)
        .values(attempts=table.c.attempts - 1)
      )
      session.commit()

  def unlock_account(account):
    # Toglie il blocco da ogni IP (anche le righe senza IP di prima di questa versione).
    with session_factory() as session:
      session.execute(
        delete(table).where(
          table.c.scope == LOGIN_ACCOUNT_SCOPE,
          table.c.bucket_start == 0,
          table.c.ip.like(f'{account_key(account)}%'),
        )
      )
      session.commit()

  return SimpleRateLimit(rate_limited, too_many_requests, login_blocked, login_succeeded, unlock_account)


class SimpleRateLimit:
  def __init__(self, rate_limited, too_many_requests, login_blocked, login_succeeded, unlock_account):
    self.rate_limited = rate_limited
    self.too_many_requests = too_many_requests
    self.login_blocked = login_blocked
    self.login_succeeded = login_succeeded
    self.unlock_account = unlock_account


def _now() -> datetime:
  return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
  return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
