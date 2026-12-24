"""Synthetic contract checks shared by router and access point sources."""

from dataclasses import replace
from ipaddress import ip_interface
import unittest

from custom_components.ha_network_center.model.network_evidence import (
    Association, Capability, Client, Coverage, Evidence, EvidenceStore, Interface,
    Link, Metric, Report, Wan,
)


class NetworkEvidenceTests(unittest.TestCase):
    def test_three_independent_profiles(self):
        store = EvidenceStore()
        for source, scope, subject, value in (
            ("upstream", "wan", "uplink", Wan(True)),
            ("upstream", "lan", "downstream-wan", Client("transit", "seen")),
            ("router", "interfaces", "wan", Interface("router", "wan", (ip_interface("192.0.2.2/24"),))),
            ("router", "lan", "host", Client("local", "lease")),
            ("ap", "radio", "host", Association("ap", band_ghz=5)),
            ("ap", "ports", "uplink", Link("ethernet", up=True)),
            ("ap", "ports", "uplink", Metric("phy_rate", 1000, "Mbit/s")),
        ):
            fact = Evidence(subject, 10, 60, value)
            report = Report(source, scope, value.capability, Coverage.COMPLETE, 10, (fact,))
            self.assertTrue(store.apply(report))
            self.assertEqual(store.active(source, scope, value.capability, 11), (fact,))
        self.assertTrue(store.active("router", "lan", Capability.CLIENTS, 11))

    def test_missing_data_replay_and_expiry(self):
        store = EvidenceStore()
        value = Evidence("host", 10, 30, Association("ap"))
        report = Report("source", "radio", Capability.ASSOCIATIONS, Coverage.COMPLETE, 10, (value,))
        store.apply(report)
        for time, coverage in enumerate((Coverage.PARTIAL, Coverage.UNAVAILABLE, Coverage.UNSUPPORTED), 11):
            store.apply(replace(report, collected_at=time, coverage=coverage, facts=()))
            self.assertEqual(store.active("source", "radio", report.capability, time), (value,))
        self.assertFalse(store.apply(report))
        self.assertEqual(store.active("source", "radio", report.capability, 30), ())
        store.apply(replace(report, collected_at=15, facts=()))
        self.assertEqual(store.active("source", "radio", report.capability, 16), ())

    def test_rejections_and_logging(self):
        fact = Evidence("private-host", 1, 3, Wan(True))
        with self.assertLogs(level="DEBUG") as logs:
            report = Report("private-router", "private-scope", Capability.WAN, Coverage.COMPLETE, 2, (fact,))
            store = EvidenceStore()
            store.apply(report)
        with self.assertNoLogs(level="DEBUG"):
            store.apply(replace(report, collected_at=2.5))
        self.assertIn("facts=1", logs.output[0])
        self.assertNotIn("private", logs.output[0])
        for changes in ({"source": ""}, {"facts": (fact, fact)}, {"coverage": Coverage.UNAVAILABLE},
                        {"capability": Capability.CLIENTS}, {"collected_at": 0}):
            with self.assertRaises(ValueError):
                replace(report, **changes)
        for changes in ({"subject": ""}, {"expires_at": 1}, {"observed_at": float("nan")}):
            with self.assertRaises(ValueError):
                replace(fact, **changes)
