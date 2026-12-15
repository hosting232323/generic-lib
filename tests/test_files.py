from io import BytesIO

import pytest
from werkzeug.datastructures import FileStorage

from api.storage.files import validate_files, IMAGE_EXTENSIONS


PNG = b'\x89PNG\r\n\x1a\n0000'
CONTENTS = {
  'foto.jpg': b'\xff\xd8\xff0000',
  'foto.png': PNG,
  'foto.webp': b'RIFF0000WEBP0000',
  'ordine.pdf': b'%PDF-1.4',
  'listino.xlsx': b'PK\x03\x040000',
  'listino.xls': b'\xd0\xcf\x11\xe00000',
  'video.mp4': b'\x00\x00\x00\x18ftypisom',
}


def upload(filename, content, mimetype='application/octet-stream'):
  return FileStorage(stream=BytesIO(content), filename=filename, content_type=mimetype)


@pytest.mark.parametrize('filename,content', CONTENTS.items())
def test_accepts_content_matching_extension(filename, content):
  assert validate_files([upload(filename, content)]) is None


@pytest.mark.parametrize('filename', CONTENTS)
def test_rejects_content_not_matching_extension(filename):
  error = validate_files([upload(filename, b'<script>alert(1)</script>')])

  assert error == f'Il contenuto non corrisponde al tipo di file: {filename}.'


def test_accepts_a_png_named_jpg():
  assert validate_files([upload('foto.jpg', PNG)], IMAGE_EXTENSIONS) is None


@pytest.mark.parametrize(
  'content', [b'GIF89a0000', b'BM0000', b'\x00\x00\x00\x1cftypavif', b'\x00\x00\x00\x18ftypheic']
)
def test_accepts_other_real_images_with_a_wrong_name(content):
  assert validate_files([upload('foto.jpg', content)], IMAGE_EXTENSIONS) is None


def test_leaves_the_stream_at_the_start():
  file = upload('foto.png', PNG)

  validate_files([file])

  assert file.stream.read() == PNG


def test_checks_content_of_files_without_extension():
  assert validate_files([upload('blob', PNG, 'image/png')]) is None
  assert (
    validate_files([upload('blob', b'testo', 'image/png')]) == 'Il contenuto non corrisponde al tipo di file: blob.'
  )


def test_reports_the_extension_first():
  error = validate_files([upload('script.sh', b'#!/bin/sh')], IMAGE_EXTENSIONS)

  assert error.startswith('Estensione non supportata: .sh.')
