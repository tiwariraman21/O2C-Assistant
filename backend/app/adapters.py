"""SAP integration abstraction. Agents and rules depend on this interface only.

MockEccAdapter serves synthetic data. EccAdapter and S4RiseAdapter are placeholders:
which interface is used (RFC/BAPI, Gateway OData, middleware) must be validated
with the client before anything is implemented here. All adapters are read-only.
"""
import os
from typing import Protocol

from . import data


class SapAdapter(Protocol):
    name: str

    def load(self) -> dict:
        """Return {customers, invoices, payments, orders} in the canonical O2C model."""


class MockEccAdapter:
    name = "mock_ecc"

    def __init__(self, seed: int = 20261208):
        self.seed = seed

    def load(self) -> dict:
        return data.build(self.seed)


class _NotConfigured:
    def load(self) -> dict:
        raise NotImplementedError(f"{self.name} adapter is not implemented: interface, authorizations and field mapping "
                                  "must be confirmed with the client first.")


class EccAdapter(_NotConfigured):
    name = "sap_ecc"


class S4RiseAdapter(_NotConfigured):
    name = "sap_s4_rise"


def get_adapter() -> SapAdapter:
    kind = os.getenv("SAP_ADAPTER", "mock_ecc")
    return {"mock_ecc": MockEccAdapter, "sap_ecc": EccAdapter, "sap_s4_rise": S4RiseAdapter}[kind]()
