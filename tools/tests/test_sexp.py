import sexp


def test_untouched_items_keep_their_text(root):
    text = (root / 'kancil-meter-vdo-73230-e.kicad_pcb').read_text()
    doc = sexp.Doc(text)
    assert len(doc.items) > 100
    assert all(it.text in text for it in doc.items[::50])


def test_values_survive_writing_and_reading():
    node = ['a', sexp.Q('two words'), ['b', '1.5', sexp.Q('say "x"')], ['c', 'yes']]
    assert sexp.parse(sexp.dumps(node)) == node
