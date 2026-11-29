import hashlib
import os

from markdown_it import MarkdownIt
from markupsafe import Markup
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import TextLexer, get_lexer_for_filename
from pygments.util import ClassNotFound

# 'js-default' is CommonMark + tables/strikethrough with raw HTML disabled.
_md = MarkdownIt('js-default')

_formatter = HtmlFormatter(cssclass='highlight', linenos='table', lineanchors='L', anchorlinenos=True)

AVATAR_COLORS = ['blue', 'azure', 'indigo', 'purple', 'pink', 'red', 'orange', 'yellow', 'lime',
                 'green', 'teal', 'cyan']


def render_markdown(text):
    return Markup(_md.render(text or ''))


def is_binary(data):
    return b'\0' in data[:8000]


def highlight_code(filename, text):
    try:
        lexer = get_lexer_for_filename(filename, stripnl=False)
    except ClassNotFound:
        lexer = TextLexer(stripnl=False)
    return Markup(highlight(text, lexer, _formatter))


def language_of(filename):
    try:
        return get_lexer_for_filename(filename).name
    except ClassNotFound:
        return 'Text'


def is_markdown(filename):
    return os.path.splitext(filename)[1].lower() in ('.md', '.markdown')


def avatar_color(username):
    digest = hashlib.sha1((username or '').encode()).digest()
    return AVATAR_COLORS[digest[0] % len(AVATAR_COLORS)]


def human_size(n):
    if n is None:
        return ''
    for unit in ('B', 'KB', 'MB'):
        if n < 1024:
            return f'{n:.0f} {unit}' if unit == 'B' else f'{n:.1f} {unit}'
        n /= 1024
    return f'{n:.1f} GB'
