from ..registry import register
from .larepublica import extract_larepublica
from .rpp import extract_rpp

@register("larepublica.pe")
def _lr(soup, html, url):
    return extract_larepublica(soup, html, url)

@register("rpp.pe")
def _rpp(soup, html, url):
    return extract_rpp(soup, html, url)
