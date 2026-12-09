import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from flask import Flask
from sqlalchemy import create_engine, select, update

import database_api
from database_api import Base, Session
import api.rate_limit as rate_limit_module
from api.rate_limit import (
  LOCK_FREE_ATTEMPTS,
  LOCK_MAX_SECONDS,
  LOGIN_MAX_ATTEMPTS_PER_IP,
  BaseRateLimitCounter,
  account_key,
  build_rate_limit,
  client_ip,
  lock_seconds,
)


class CounterRow(BaseRateLimitCounter):
  __tablename__ = 'test_rate_limit_counter'


limiter = build_rate_limit(CounterRow)
app = Flask(__name__)


@pytest.fixture(autouse=True)
def database():
  previous = database_api.engine
  folder = tempfile.mkdtemp()
  database_api.engine = create_engine(f'sqlite:///{Path(folder) / "rate_limit.db"}')
  Base.metadata.create_all(database_api.engine, tables=[CounterRow.__table__])
  yield
  database_api.engine.dispose()
  database_api.engine = previous


@pytest.fixture(autouse=True)
def request_context():
  with app.test_request_context(headers={'CF-Connecting-IP': '203.0.113.1'}):
    yield


def age_locks(seconds):
  with Session() as session:
    for row in session.execute(select(CounterRow).where(CounterRow.bucket_start == 0)).scalars().all():
      session.execute(
        update(CounterRow)
        .where(CounterRow.id == row.id)
        .values(updated_at=rate_limit_module._now() - timedelta(seconds=seconds))
      )
    session.commit()


def fail_until_locked(account):
  for _ in range(LOCK_FREE_ATTEMPTS):
    assert not limiter.login_blocked(account)
  assert limiter.login_blocked(account)


def test_client_ip_prefers_cloudflare_header():
  assert client_ip() == '203.0.113.1'
  with app.test_request_context(headers={'X-Forwarded-For': '198.51.100.9'}, environ_base={'REMOTE_ADDR': '10.0.0.1'}):
    assert client_ip() == '10.0.0.1'


def test_lock_grows_up_to_the_cap():
  assert lock_seconds(LOCK_FREE_ATTEMPTS - 1) == 0
  assert lock_seconds(LOCK_FREE_ATTEMPTS) == 60
  assert lock_seconds(LOCK_FREE_ATTEMPTS + 1) == 120
  assert lock_seconds(LOCK_FREE_ATTEMPTS + 50) == LOCK_MAX_SECONDS


def test_rate_limited_counts_per_scope_and_ip():
  assert [limiter.rate_limited('a', 'x', 2) for _ in range(3)] == [False, False, True]
  assert not limiter.rate_limited('b', 'x', 2)
  assert not limiter.rate_limited('a', 'y', 2)


def test_too_many_requests_limits_the_account_across_ips():
  for ip in ['198.51.100.1', '198.51.100.2']:
    with app.test_request_context(headers={'CF-Connecting-IP': ip}):
      assert not limiter.too_many_requests('reset', 10, 'Vittima@Test.it ', 2)
  assert limiter.too_many_requests('reset', 10, 'vittima@test.it', 2)
  assert not limiter.too_many_requests('reset', 10, 'altro@test.it', 2)


def test_too_many_requests_limits_the_ip():
  assert not limiter.too_many_requests('public', 1)
  assert limiter.too_many_requests('public', 1)


def test_account_is_locked_progressively():
  fail_until_locked('user@test.it')

  age_locks(61)
  assert not limiter.login_blocked('user@test.it')
  age_locks(61)
  assert limiter.login_blocked('user@test.it')
  age_locks(121)
  assert not limiter.login_blocked('user@test.it')


def test_success_unlocks_the_account():
  fail_until_locked('user@test.it')

  limiter.login_succeeded('USER@test.it')

  assert not limiter.login_blocked('user@test.it')


def test_lock_is_per_ip_so_a_stranger_cannot_lock_the_owner_out():
  with app.test_request_context(headers={'CF-Connecting-IP': '198.51.100.7'}):
    fail_until_locked('user@test.it')
  assert not limiter.login_blocked('user@test.it')


def test_unlock_account_clears_every_ip():
  for ip in ['198.51.100.1', '198.51.100.2']:
    with app.test_request_context(headers={'CF-Connecting-IP': ip}):
      fail_until_locked('user@test.it')

  limiter.unlock_account('USER@test.it')

  for ip in ['198.51.100.1', '198.51.100.2']:
    with app.test_request_context(headers={'CF-Connecting-IP': ip}):
      assert not limiter.login_blocked('user@test.it')


def test_old_failures_are_forgotten():
  fail_until_locked('user@test.it')
  age_locks(rate_limit_module.LOCK_MEMORY_SECONDS + 1)

  fail_until_locked('user@test.it')


def test_failures_are_limited_per_ip_and_successes_are_refunded():
  for index in range(LOGIN_MAX_ATTEMPTS_PER_IP):
    assert not limiter.login_blocked(f'ok{index}@test.it')
    limiter.login_succeeded(f'ok{index}@test.it')
  for index in range(LOGIN_MAX_ATTEMPTS_PER_IP):
    assert not limiter.login_blocked(f'ko{index}@test.it')
  assert limiter.login_blocked('nuovo@test.it')


def test_cleanup_drops_expired_rows(monkeypatch):
  limiter.login_blocked('user@test.it')
  age_locks(rate_limit_module.LOCK_MEMORY_SECONDS + 1)
  monkeypatch.setattr(rate_limit_module.time, 'time', lambda: 10 * rate_limit_module.WINDOW_SECONDS)
  limiter.rate_limited('old', 'x', 5)
  monkeypatch.setattr(rate_limit_module.time, 'time', lambda: 20 * rate_limit_module.WINDOW_SECONDS)

  limiter.rate_limited('new', 'x', 5)

  with Session() as session:
    keys = {row.ip for row in session.execute(select(CounterRow)).scalars().all()}
  assert 'old' not in keys
  assert not any(key.startswith(account_key('user@test.it')) for key in keys)
  assert 'new' in keys
