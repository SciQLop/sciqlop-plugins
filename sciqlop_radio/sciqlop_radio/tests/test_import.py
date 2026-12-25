def test_package_imports():
    import sciqlop_radio
    assert callable(sciqlop_radio.load)
