import tempfile
from pathlib import Path

import pytest
from flask import Flask
from sqlalchemy import Column, Integer, create_engine

import api.users as users
import database_api
from database_api import Session
from database_api.operations import create, update
from api.users.security import verify_password
from api.users.setup import User, create_pass_token, get_user_by_pass_token


class ResetUser(User):
  __tablename__ = 'test_reset_user'

  id = Column(Integer, primary_key=True, autoincrement=True)


MAIL = {'subject': 'Reset', 'body': '{domain}/password/{token}'}
TRUSTED = 'https://trusted.it'


@pytest.fixture(autouse=True)
def store():
  path = Path(tempfile.mkdtemp(prefix='reset-test-')) / 'reset.sqlite'
  engine = create_engine(f'sqlite:///{path}')
  ResetUser.__table__.create(engine)
  database_api.engine = engine
  yield
  database_api.engine = None
  engine.dispose()


@pytest.fixture
def sent(monkeypatch):
  mails = []
  monkeypatch.setattr(users, 'IS_DEV', False)
  monkeypatch.setattr(users, 'send_email', lambda email, body, subject, signature=None: mails.append(body))
  return mails


def ask(email, origin):
  with Flask(__name__).test_request_context(headers={'Origin': origin} if origin else {}):
    return users.ask_change_password(email, MAIL, allowed_origins=[TRUSTED])


def register(email, origin):
  with Flask(__name__).test_request_context(headers={'Origin': origin}):
    return users.register_user(email, MAIL, allowed_origins=[TRUSTED])


def test_reset_link_uses_a_trusted_origin(sent):
  create(ResetUser, {'email': 'a@test.it'})

  assert ask('a@test.it', TRUSTED)['status'] == 'ok'
  assert sent[0].startswith(f'{TRUSTED}/password/')
  assert get_user_by_pass_token(sent[0].rsplit('/', 1)[1]).email == 'a@test.it'


@pytest.mark.parametrize('origin', ['https://evil.tld', None])
def test_untrusted_origin_sends_nothing(sent, origin):
  create(ResetUser, {'email': 'a@test.it'})

  assert ask('a@test.it', origin)['status'] == 'ko'
  assert sent == []


def test_unknown_email_gets_the_same_answer(sent):
  create(ResetUser, {'email': 'a@test.it'})

  assert ask('nessuno@test.it', TRUSTED) == ask('a@test.it', TRUSTED)
  assert len(sent) == 1


def test_registration_from_untrusted_origin_creates_no_user(sent):
  assert register('a@test.it', 'https://evil.tld')['status'] == 'ko'
  with Session() as session:
    assert session.query(ResetUser).count() == 0


@pytest.mark.parametrize('token', [None, '', 'senza-scadenza', '9999999999_', 123])
def test_malformed_tokens_never_match_a_user(token):
  create(ResetUser, {'email': 'a@test.it', 'pass_token': token if isinstance(token, str) else None})

  assert get_user_by_pass_token(token) is None


def test_expired_token_is_rejected():
  user = create(ResetUser, {'email': 'a@test.it'})
  token = create_pass_token(-1)
  update(user, {'pass_token': token})

  assert get_user_by_pass_token(token) is None


def test_plaintext_passwords_are_no_longer_accepted():
  assert not verify_password('segreta', 'segreta')
