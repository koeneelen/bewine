def test_package_imports():
    import bewine.classify  # noqa: F401
    import bewine.cli  # noqa: F401
    import bewine.delta  # noqa: F401
    import bewine.export_wine  # noqa: F401
    from bewine.stores import stores_for_drink

    assert stores_for_drink("wine") == ()
