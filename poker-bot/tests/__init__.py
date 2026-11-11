"""Canonical unittest module runs use the same isolation as full discovery."""

import unittest

from tests.io_isolation import IsolatedSuite, begin_isolation

begin_isolation()
unittest.defaultTestLoader.suiteClass = IsolatedSuite
