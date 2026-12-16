"""Bounded inventory and explicit single-file extraction for local 7-Zip inputs."""
from pathlib import Path
import struct

MAGIC = b"7z\xbc\xaf\x27\x1c"
_MAX_MEMBERS = 4096
_MAX_EXPANDED = 1024**3
_MAX_MEMBER = 512 * 1024**2


class SevenZipError(ValueError):
    pass


def _py7zr():
    try:
        import py7zr
    except ImportError as error:
        raise SevenZipError("Install Port Tool with the optional archives dependency to read 7-Zip members.") from error
    return py7zr


def _entries(archive):
    if archive.needs_password():
        raise SevenZipError("Encrypted 7-Zip archives are not supported")
    files = archive.list()
    if len(files) > _MAX_MEMBERS or any(type(entry.uncompressed) is not int or entry.uncompressed < 0 for entry in files):
        raise SevenZipError("The 7-Zip entries exceed supported bounds or have an invalid size")
    if sum(entry.uncompressed for entry in files) > _MAX_EXPANDED:
        raise SevenZipError("The 7-Zip archive exceeds the local unpacking limit")
    return files


def inventory(path):
    try:
        py7zr = _py7zr()
    except SevenZipError as error:
        return [], [str(error)]
    try:
        with py7zr.SevenZipFile(path) as archive:
            return ([{"path": entry.filename, "size": entry.uncompressed,
                      "compressed_size": entry.compressed}
                     for entry in _entries(archive) if entry.is_file and not entry.is_symlink], [])
    except (py7zr.exceptions.ArchiveError, py7zr.exceptions.PasswordRequired, OSError, EOFError, struct.error) as error:
        raise SevenZipError(f"Cannot read 7-Zip archive: {error}") from error


def extract(archive_path, member, output, validate_member):
    py7zr = _py7zr()
    from py7zr.io import Py7zIO, WriterFactory
    target = Path(output)
    validate_member(member)

    class SelectedWriter(Py7zIO):
        def __init__(self, handle, expected):
            self.handle, self.expected, self.maximum = handle, expected, 0

        def write(self, data):
            upper = self.handle.tell() + len(data)
            if upper > self.expected:
                raise SevenZipError("Selected 7-Zip member exceeded its reported size")
            length = self.handle.write(data)
            self.maximum = max(self.maximum, self.handle.tell())
            return length

        def read(self, size=None):
            return self.handle.read(-1 if size is None else size)

        def seek(self, offset, whence=0):
            return self.handle.seek(offset, whence)

        def flush(self):
            self.handle.flush()

        def size(self):
            return self.maximum

    class SelectedFactory(WriterFactory):
        def __init__(self, writer):
            self.writer, self.created = writer, False

        def create(self, filename):
            normalized = Path(filename).as_posix()
            if self.created or normalized != member:
                raise SevenZipError("Unexpected output member while unpacking 7-Zip input")
            self.created = True
            return self.writer

    created = False
    try:
        with py7zr.SevenZipFile(archive_path) as archive:
            indexed = _entries(archive)
            matches = [entry for entry in indexed if entry.filename.casefold() == member.casefold()]
            if len(matches) != 1 or matches[0].filename != member:
                raise SevenZipError("Select exactly one unambiguous 7-Zip member")
            entry = matches[0]
            if not entry.is_file or entry.is_symlink:
                raise SevenZipError("Select a regular 7-Zip member")
            if entry.uncompressed > _MAX_MEMBER:
                raise SevenZipError("Selected 7-Zip member exceeds the local extraction size limit")
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                handle = target.open("xb+")
            except FileExistsError as error:
                raise SevenZipError("Extraction output already exists") from error
            created = True
            with handle:
                writer = SelectedWriter(handle, entry.uncompressed)
                factory = SelectedFactory(writer)
                archive.extract(targets=[member], factory=factory)
                if not factory.created or writer.size() != entry.uncompressed:
                    raise SevenZipError("Selected 7-Zip member was incomplete")
    except BaseException as error:
        if created:
            target.unlink(missing_ok=True)
        if isinstance(error, (py7zr.exceptions.ArchiveError, py7zr.exceptions.PasswordRequired, EOFError, struct.error)):
            raise SevenZipError(f"Cannot extract 7-Zip archive: {error}") from error
        raise
    return target
