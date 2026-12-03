from flask import request
from google.oauth2 import id_token
from google.auth.transport import requests

from ..email import send_email
from ..settings import IS_DEV
from database_api.operations import create, delete, update
from .setup import (
  get_user_by_email,
  create_pass_token,
  User,
  GOOGLE_CLIENT_ID,
  RESET_TOKEN_MINUTES,
  REGISTRATION_TOKEN_MINUTES,
)


def _format_email_body(body, **kwargs):
  if isinstance(body, dict):
    return {key: value.format(**kwargs) for key, value in body.items()}
  return body.format(**kwargs)


def _trusted_origin(allowed_origins):
  origin = request.origin
  if origin and (IS_DEV or origin in allowed_origins):
    return origin
  return None


def register_user(
  email: str,
  register_email: dict,
  password: str = None,
  params: dict = None,
  signature: dict | str = None,
  allowed_origins: list = (),
):
  if get_user_by_email(email):
    return {'status': 'ko', 'message': 'Email già in uso'}

  params = {**(params or {}), 'email': email}
  if password:
    params['password'] = password
    user = create(User.__subclasses__()[0], params)
    return {'status': 'ok', 'message': 'Utente registrato'}

  else:
    origin = _trusted_origin(allowed_origins)
    if not origin:
      return {'status': 'ko', 'message': 'Origine non autorizzata'}

    params['pass_token'] = create_pass_token(REGISTRATION_TOKEN_MINUTES)
    user: User = create(User.__subclasses__()[0], params)
    send_email(
      user.email,
      _format_email_body(register_email['body'], domain=origin, token=user.pass_token),
      register_email['subject'],
      signature=signature,
    )
    return {
      'status': 'ok',
      'message': 'Hai ricevuto una mail per verificare il tuo account e proseguire la registrazione',
    }


def delete_user(email: str):
  user = get_user_by_email(email)
  if not user:
    return {'status': 'ko', 'message': 'Utente non trovato'}
  delete(user)
  return {'status': 'ok', 'message': 'Utente eliminato'}


def ask_change_password(
  email: str, change_password_email: dict, signature: dict | str = None, allowed_origins: list = ()
):
  origin = _trusted_origin(allowed_origins)
  if not origin:
    return {'status': 'ko', 'message': 'Origine non autorizzata'}

  user = get_user_by_email(email)
  if user:
    user: User = update(user, {'pass_token': create_pass_token(RESET_TOKEN_MINUTES)})
    send_email(
      user.email,
      _format_email_body(change_password_email['body'], domain=origin, token=user.pass_token),
      change_password_email['subject'],
      signature=signature,
    )

  return {'status': 'ok', 'message': "Se l'indirizzo è registrato, riceverai una mail per cambiare la password"}


def google_login(google_token: str, register_email: dict = None, params: dict = None, allowed_origins: list = ()):
  email = id_token.verify_oauth2_token(google_token, requests.Request(), GOOGLE_CLIENT_ID)['email']
  user = get_user_by_email(email)

  if not user:
    if not register_email:
      return {'status': 'ko', 'message': 'User not found and registration is not enabled'}

    register_result = register_user(
      email=email, register_email=register_email, password=None, params=params, allowed_origins=allowed_origins
    )
    if register_result['status'] == 'ko':
      return register_result
    user = get_user_by_email(email)

  return {'status': 'ok', 'user_id': user.id}
