import json
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import pytest
from dragon.discovery import FetchResponse, fetch_and_extract_source, discover_rss, _extract_html_anchor_links
from dragon.institutional_navigation import extract_listing_child_links, select_listing_child_link
from dragon.deep_research_executor import GdeltDocSearchAdapter, ResearchExecutorError


def test_item_dates_relevance_and_complete_anchor_scan():
    base = 'https://agency.example/list'
    html = ('<html>' + '<a href="/nav">navigation</a>' * 220 +
            '<div><div class="date">8 Déc 2030</div><a href="/a.pdf">Rapport audit annuel au titre de 2029-2030</a></div>' +
            '<div><div class="date">9 Déc 2030</div><a href="/party.pdf">Fête et cérémonie</a></div>' +
            '<a href="/2031/01/unknown.pdf">Rapport non daté</a>' +
            '<a href="/old.pdf">Rapport de contrôle 2020</a></html>')
    links = _extract_html_anchor_links(html.encode(), base_url=base)
    raw = {'url':base, 'links':links}
    ranked = extract_listing_child_links(raw, semantic_target='ACCOUNTABILITY', edition_date='2030-12-11', expected_artifact_family='REPORT')
    assert ranked[0]['url'].endswith('/a.pdf')
    assert ranked[0]['possible_date'] == '2030-12-08'
    assert ranked[0]['date_provenance']['kind'] == 'LISTING_ITEM_DATE'
    assert next(x for x in ranked if '/unknown.pdf' in x['url'])['possible_date'] is None
    assert next(x for x in ranked if '/old.pdf' in x['url'])['possible_date'] is None
    # A strongly relevant older item wins over a newer unrelated event.
    raw['links'] = [{'url':'https://agency.example/audit.pdf','text':'Rapport audit contrôle','listing_date':{'normalized':'2020-01-01','kind':'LISTING_ITEM_DATE'}}, {'url':'https://agency.example/fete.pdf','text':'Fête','listing_date':{'normalized':'2030-12-10','kind':'LISTING_ITEM_DATE'}}]
    assert select_listing_child_link(raw, semantic_target='ACCOUNTABILITY', edition_date='2030-12-11')['url'].endswith('audit.pdf')


def test_shared_container_date_not_inherited():
    links = _extract_html_anchor_links(b'<div><div class="date">8 Dec 2030</div><a href="/a">Report</a><a href="/b">Other</a></div>', base_url='https://agency.example/')
    assert all(not x.get('listing_date') for x in links)


def test_feed_date_preserved():
    leads = discover_rss(b'<rss><channel><item><title>Report</title><link>https://agency.example/a</link><pubDate>Tue, 08 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>',provider_id='rss',endpoint='https://agency.example/rss')
    assert leads[0]['publication_date']['raw'] == 'Tue, 08 Dec 2026 10:00:00 GMT'
    assert leads[0]['publication_date']['kind'] == 'FEED_PUBLICATION'


def test_gdelt_explicit_retrospective_window():
    adapter = GdeltDocSearchAdapter(adapter_id='gdelt',base_url='https://api.gdeltproject.org/api/v2/doc/doc',timeout_seconds=10,maximum_bytes=1000,maximum_results=5)
    params = parse_qs(urlsplit(adapter._search_url({'query':'transport','event_context':{'research_date':'2026-12-11'},'search_date_window':{'start':'2026-12-01','end':'2026-12-10'}})).query)
    assert params['startdatetime'] == ['20261201000000']
    assert params['enddatetime'] == ['20261210235959']
    with pytest.raises(ResearchExecutorError):
        adapter._search_url({'search_date_window':{'start':'2026-12-12','end':'2026-12-01'}})


def test_genuine_listing_replay():
    common = Path(subprocess.check_output(['git','rev-parse','--git-common-dir'],text=True).strip())
    root = common/'dragon-direct-source-diagnostic'
    if not root.exists(): pytest.skip('Preserved genuine diagnostic required')
    rows = json.loads((root/'records.json').read_text(encoding='utf8'))
    listing = rows[0]
    body = (root/'capsules'/(listing['capsule']['artifact_id']+'.body')).read_bytes()
    raw = fetch_and_extract_source(listing['url'],transport=lambda *_:FetchResponse(listing['url'],200,'text/html',body))
    selected = select_listing_child_link(raw,semantic_target='ACCOUNTABILITY',edition_date='2026-12-11',expected_artifact_family='PRESS_RELEASE')
    expected = next(link['url'] for link in listing['raw']['links'] if isinstance(link,dict) and '2025-2026' in str(link.get('text')))
    assert selected['url'] == expected
    assert selected['possible_date'] == '2026-12-08'
    assert listing['selected']['url'] != selected['url']
