#!/usr/bin/env python
# -*- coding: utf-8 -*-

import unittest

from exporter import supported_fod_version


class FodVersionTests(unittest.TestCase):

    def test_supported_versions(self):
        # Sprawdz wszystkie wersje z analizowanego zakresu.
        for patch in range(22, 39):
            version = f"3.5.{patch}"

            with self.subTest(version=version):
                self.assertTrue(supported_fod_version(version))

    def test_unsupported_versions(self):
        # Odrzuc wersje spoza zakresu oraz inne galezie.
        versions = [
            "3.5.0",
            "3.5.21",
            "3.5.39",
            "3.5.100",
            "3.4.38",
            "3.6.0",
            "4.0.0",
        ]

        for version in versions:
            with self.subTest(version=version):
                self.assertFalse(supported_fod_version(version))

    def test_invalid_versions(self):
        # Nie akceptuj niejednoznacznych formatow.
        versions = [
            None,
            True,
            False,
            35,
            3.5,
            [],
            {},
            "",
            "3.5",
            "3.5.022",
            "3.5.28-dev",
            "3.5.28+build",
            "v3.5.28",
            " 3.5.28",
            "3.5.28 ",
            "3.5.28\n",
        ]

        for version in versions:
            with self.subTest(version=version):
                self.assertFalse(supported_fod_version(version))


if __name__ == "__main__":
    unittest.main()
