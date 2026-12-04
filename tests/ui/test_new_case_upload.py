"""Reading an uploaded application file on the New Case page."""

from src.ui import new_case

# The byte order mark Windows Notepad writes at the start of a "UTF-8 with BOM" file.
BOM = b"\xef\xbb\xbf"


class FakeUpload:
    """Stands in for Streamlit's uploaded file: only getvalue() is used."""

    def __init__(self, data):
        self.data = data

    def getvalue(self):
        return self.data


def _uploader_giving(data):
    """Return a stand-in for st.file_uploader that hands back these bytes."""

    def file_uploader(*args, **kwargs):
        return FakeUpload(data)

    return file_uploader


def test_read_upload_file_saved_with_a_byte_order_mark_is_read(monkeypatch):
    monkeypatch.setattr(
        new_case.st, "file_uploader", _uploader_giving(BOM + b'{"a": 1}')
    )

    payload = new_case.read_upload()

    assert payload == {"a": 1}
