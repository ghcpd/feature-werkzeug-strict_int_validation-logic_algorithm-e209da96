import json
from os import path
from random import randrange
from random import sample
from urllib.parse import urlsplit

from jinja2 import Environment
from jinja2 import FileSystemLoader
from werkzeug.http import dump_options_header
from werkzeug.http import format_content_type
from werkzeug.http import parse_options_header
from werkzeug.http import unquote_header_value
from werkzeug.local import Local
from werkzeug.local import LocalManager
from werkzeug.routing import Map
from werkzeug.routing import Rule
from werkzeug.utils import cached_property
from werkzeug.wrappers import Response

TEMPLATE_PATH = path.join(path.dirname(__file__), "templates")
STATIC_PATH = path.join(path.dirname(__file__), "static")
ALLOWED_SCHEMES = frozenset(["http", "https", "ftp", "ftps"])
URL_CHARS = "abcdefghijkmpqrstuvwxyzABCDEFGHIJKLMNPQRST23456789"
DEFAULT_CHARSET = "utf-8"
MAX_URL_LENGTH = 2048

local = Local()
local_manager = LocalManager([local])
application = local("application")

url_map = Map([Rule("/static/<file>", endpoint="static", build_only=True)])

jinja_env = Environment(loader=FileSystemLoader(TEMPLATE_PATH))


def expose(rule, **kw):
    def decorate(f):
        kw["endpoint"] = f.__name__
        url_map.add(Rule(rule, **kw))
        return f

    return decorate


def url_for(endpoint, _external=False, **values):
    return local.url_adapter.build(endpoint, values, force_external=_external)


jinja_env.globals["url_for"] = url_for


def _build_content_type(mimetype, charset=None):
    """Build a Content-Type header value with optional charset parameter.

    Uses werkzeug's format_content_type for proper header formatting.
    """
    return format_content_type(mimetype, charset=charset)


def render_template(template, charset=None, **context):
    """Render a Jinja2 template and return an HTTP response.

    The Content-Type header is properly constructed with the charset parameter
    using werkzeug's header formatting utilities.
    """
    charset = charset or DEFAULT_CHARSET
    content_type = _build_content_type("text/html", charset)
    return Response(
        jinja_env.get_template(template).render(**context),
        content_type=content_type,
    )


def json_response(data, status=200):
    """Create a JSON response with proper Content-Type header."""
    content_type = _build_content_type("application/json", DEFAULT_CHARSET)
    return Response(
        json.dumps(data, ensure_ascii=False),
        status=status,
        content_type=content_type,
    )


def _is_valid_port(port):
    """Check if a port number is valid (1-65535)."""
    if port is None:
        return True
    return isinstance(port, int) and 1 <= port <= 65535


def validate_url(url):
    """Validate a URL by checking its scheme, length, host, and port.

    Returns True if the URL has an allowed scheme, is within
    the maximum allowed length, has a valid host, and a valid port number.
    """
    if not url or len(url) > MAX_URL_LENGTH:
        return False
    parts = urlsplit(url)
    if parts[0] not in ALLOWED_SCHEMES:
        return False
    if not parts[1]:
        return False
    if not _is_valid_port(parts.port):
        return False
    return True


def parse_content_type(header_value):
    """Parse a Content-Type header into mimetype and parameters.

    Uses werkzeug's parse_options_header for robust parsing, and
    unquote_header_value for proper parameter unquoting.
    """
    mimetype, params = parse_options_header(header_value)
    cleaned = {}
    for key, value in params.items():
        cleaned[key] = unquote_header_value(value)
    return mimetype, cleaned


def negotiate_content_type(request, supported_types=None):
    """Determine the best content type for a response based on the request's
    Accept header and the supported content types.

    Returns the matching content type or the first supported type as default.
    """
    if supported_types is None:
        supported_types = ["text/html", "application/json"]
    accept = request.headers.get("Accept", "")
    for content_type in supported_types:
        if content_type in accept or "*/*" in accept:
            return content_type
    return supported_types[0]


def get_random_uid():
    return "".join(sample(URL_CHARS, randrange(3, 9)))


class Pagination:
    def __init__(self, results, per_page, page, endpoint):
        self.results = results
        self.per_page = per_page
        self.page = page
        self.endpoint = endpoint

    @cached_property
    def count(self):
        return len(self.results)

    @cached_property
    def entries(self):
        return self.results[
            ((self.page - 1) * self.per_page) : (
                ((self.page - 1) * self.per_page) + self.per_page
            )
        ]

    @property
    def has_previous(self):
        """Return True if there are pages before the current one."""
        return self.page > 1

    @property
    def has_next(self):
        """Return True if there are pages after the current one."""
        return self.page < self.pages

    @property
    def previous(self):
        """Return the URL for the previous page."""
        return url_for(self.endpoint, page=self.page - 1)

    @property
    def next(self):
        """Return the URL for the next page."""
        return url_for(self.endpoint, page=self.page + 1)

    @property
    def pages(self):
        """Return the number of pages."""
        return max(0, self.count - 1) // self.per_page + 1

    def __len__(self):
        """Return the total number of results."""
        return self.count

    def __bool__(self):
        """Return True if there are any results."""
        return self.count > 0

    def to_dict(self):
        """Serialize pagination state for JSON responses."""
        return {
            "page": self.page,
            "per_page": self.per_page,
            "total": self.count,
            "pages": self.pages,
            "has_previous": self.has_previous,
            "has_next": self.has_next,
        }
