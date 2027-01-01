"""Separate legal signing mode from the ID-only operational release.

An owner explicitly enabling the operational release does not attest that
Render is in Russia or that the code is a legally verified electronic
signature. Actual identities and documents must remain on the device.
"""
def modes(config):
    single=bool(config.get("LOCAL_SIGNING_SINGLE_WORKER"))
    legal=bool(single and config.get("LOCAL_SIGNING_READY")
               and config.get("LOCAL_SIGNING_REGION")=="RU"
               and config.get("LOCAL_SIGNING_RULES_APPROVED"))
    operational=bool(single and config.get("LOCAL_OPERATIONAL_READY") and not legal)
    live=legal or operational
    preview=bool(config.get("LOCAL_SIGNING_PREVIEW")) and not live
    return legal,operational,live,preview
