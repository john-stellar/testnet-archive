"""Describe the submitted Soroban host-function arm, without inferring effects."""

from hashlib import sha256

from stellar_sdk import Network, StrKey, xdr

from operation_transfers import effective_source, asset_identity
from invocation_arguments import invocation_arguments


def contract_address(address):
    if address.type.name == "SC_ADDRESS_TYPE_CONTRACT":
        return StrKey.encode_contract(address.to_xdr_bytes()[-32:])
    # Preserve non-contract addresses, including malformed invocation targets.
    return address.to_xdr()


def host_function_details(envelope, operation):
    if operation.body.type.name != "INVOKE_HOST_FUNCTION":
        return None
    op = operation.body.invoke_host_function_op
    host = op.host_function
    kind = host.type.name
    row = {"source": effective_source(envelope, operation), "kind": kind,
           "authorization_count": len(op.auth)}
    if kind == "HOST_FUNCTION_TYPE_INVOKE_CONTRACT":
        call = host.invoke_contract
        raw = call.function_name.to_xdr_bytes()
        size = int.from_bytes(raw[:4], "big")
        return {**row, "target": contract_address(call.contract_address),
                "target_type": call.contract_address.type.name,
                "function_hex": raw[4:4 + size].hex(),
                "argument_count": len(call.args),
                "arguments": invocation_arguments(call.args)}
    if kind == "HOST_FUNCTION_TYPE_UPLOAD_CONTRACT_WASM":
        raw = host.to_xdr_bytes()[4:]
        size = int.from_bytes(raw[:4], "big")
        return {**row, "wasm_sha256": sha256(raw[4:4 + size]).hexdigest(),
                "wasm_bytes": size}
    if kind in ("HOST_FUNCTION_TYPE_CREATE_CONTRACT", "HOST_FUNCTION_TYPE_CREATE_CONTRACT_V2"):
        create = (host.create_contract if kind.endswith("CREATE_CONTRACT")
                  else host.create_contract_v2)
        preimage = create.contract_id_preimage
        executable = create.executable
        tag = int(xdr.EnvelopeType.ENVELOPE_TYPE_CONTRACT_ID).to_bytes(4, "big")
        network_id = sha256(Network.TESTNET_NETWORK_PASSPHRASE.encode()).digest()
        contract = sha256(tag + network_id + preimage.to_xdr_bytes()).digest()
        row.update({"derived_contract": StrKey.encode_contract(contract),
                    "preimage_type": preimage.type.name,
                    "executable_type": executable.type.name,
                    "constructor_argument_count": (0 if kind.endswith("CREATE_CONTRACT")
                                                   else len(create.constructor_args))})
        if preimage.type.name == "CONTRACT_ID_PREIMAGE_FROM_ASSET":
            row["asset"] = asset_identity(preimage.from_asset)
        else:
            row["deployer_xdr"] = preimage.from_address.address.to_xdr()
            row["salt"] = preimage.from_address.salt.to_xdr_bytes().hex()
        if executable.type.name == "CONTRACT_EXECUTABLE_WASM":
            row["wasm_sha256"] = executable.wasm_hash.to_xdr_bytes().hex()
        return row
    # A newly introduced arm remains identifiable without guessing its fields.
    return row
