"""A phone as the camera: the PC serves it on the local network and does all the scoring."""

from backend.phone.server import PhoneHub, PhoneServer, lan_addresses

__all__ = ["PhoneHub", "PhoneServer", "lan_addresses"]
