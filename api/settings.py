import os
from dotenv import load_dotenv


load_dotenv()


API_PREFIX = os.environ.get('API_PREFIX')
SWAGGER_KEY = os.environ.get('SWAGGER_KEY')
# Spento se non impostato: un ambiente configurato a meta' non deve accettare qualsiasi origine.
IS_DEV = int(os.environ.get('IS_DEV', 0)) == 1
TELEGRAM_TOKEN = os.environ.get('TELEGRAM_TOKEN')
PROJECT_NAME = os.environ.get('PROJECT_NAME', 'default')

SERVER_NAME = os.environ.get('SERVER_NAME')
BACKUP_FOLDER = os.environ.get('BACKUP_FOLDER')
RESTIC_PASSWORD = os.environ.get('RESTIC_PASSWORD')
BACKUP_SSH_CONFIG = os.environ.get('BACKUP_SSH_CONFIG')
AWS_ACCESS_KEY_ID = os.environ.get('AWS_ACCESS_KEY_ID')
AWS_SECRET_ACCESS_KEY = os.environ.get('AWS_SECRET_ACCESS_KEY')
BACKUP_DAYS = int(os.environ.get('BACKUP_DAYS', 20))
POSTGRES_DOCKER_CONTAINER = os.environ.get('POSTGRES_DOCKER_CONTAINER')
