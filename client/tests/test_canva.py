from agent.server import canva_embed_url, canva_parse_pages


def test_embed_url():
    for u in ["https://www.canva.com/design/DAGx/TOK/edit", "https://www.canva.com/design/DAGx/TOK/view",
              "https://www.canva.com/design/DAGx/TOK/view?embed", "https://www.canva.com/design/DAGx/TOK/watch?utm=1"]:
        assert canva_embed_url(u) == "https://www.canva.com/design/DAGx/TOK/view?embed"
    assert canva_embed_url("https://example.com/x") == "https://example.com/x"


def test_parse_pages():
    html = '"A?":"i","a":"PAAAAAAAAAAAAAAA" "A?":"i","a":"PBBBBBBBBBBBBBBB" "A?":"i","a":"PAAAAAAAAAAAAAAA"'
    assert canva_parse_pages(html) == 2
    assert canva_parse_pages("") == 0
