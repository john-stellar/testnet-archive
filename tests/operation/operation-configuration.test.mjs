import assert from "node:assert/strict";
import test from "node:test";
import {validateIndex} from "../../web/search/search.mjs";
import {operationPage} from "../../web/operation/operation-listing.mjs";
import {configurationSummary} from "../../web/operation/operation-configuration.mjs";

const hash = "ab".repeat(32), source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const options = {source, clear_flags:0, master_weight:255, home_domain_hex:"",
  signer:{key_xdr:"00000000" + "11".repeat(32), weight:0}};
const index = (types, details) => ({schema:"stellar-testnet-search-v1",reset_date:"2025-06-18",
  source_uri:"source",artifact_sha256:hash,ledgers:[{sequence:2,transaction_hashes:[hash],
    transaction_operations:{[hash]:types},
    ...(details === undefined ? {} : {transaction_operation_configuration:{[hash]:details}})}]});

test("preserve zero, absent and empty configuration fields and exact sequence", () => {
  const data = validateIndex(index(["SET_OPTIONS","MANAGE_DATA","MANAGE_DATA","BUMP_SEQUENCE","CREATE_ACCOUNT"],
    [options,{source,name_hex:"6b",value_hex:""},{source,name_hex:"6b",value_hex:null},
      {source,bump_to:"9223372036854775807"},null]));
  const first = operationPage([data],null,1), next = operationPage([data],first.nextCursor,4);
  assert.deepEqual(first.rows[0].configuration,options);
  assert.match(configurationSummary("SET_OPTIONS",options),/Clear flags: 0; Master weight: 255/);
  assert.match(configurationSummary("SET_OPTIONS",options),/Weight: 0 \(remove signer\)/);
  assert.doesNotMatch(configurationSummary("SET_OPTIONS",options),/Set flags:/);
  assert.match(configurationSummary(next.rows[0].type,next.rows[0].configuration),/Set data value: "" \(empty\)/);
  assert.match(configurationSummary(next.rows[1].type,next.rows[1].configuration),/Delete data entry/);
  assert.match(configurationSummary(next.rows[2].type,next.rows[2].configuration),/9223372036854775807/);
  assert.equal(configurationSummary(next.rows[3].type,next.rows[3].configuration),"—");
  assert.match(configurationSummary("SET_OPTIONS",operationPage([validateIndex(index(["SET_OPTIONS"]))]).rows[0].configuration),/Unavailable/);
});

test("reject malformed or misassociated configuration", () => {
  for (const row of [{...options,clear_flags:-1},{...options,master_weight:2**32},
    {...options,home_domain_hex:"xx"},{...options,source:"invalid"},
    {...options,signer:{key_xdr:"00000003"+"00".repeat(32)+"00000041",weight:1}},
    {...options,extra:1}]) {
    assert.throws(() => validateIndex(index(["SET_OPTIONS"],[row])),/Invalid operation configuration/);
  }
  assert.throws(() => validateIndex(index(["PAYMENT"],[options])),/Invalid operation configuration/);
  assert.throws(() => validateIndex(index(["SET_OPTIONS"],[])),/Invalid operation configuration/);
  assert.throws(() => validateIndex(index(["BUMP_SEQUENCE"],[{source,bump_to:"9223372036854775808"}])),/Invalid operation configuration/);
  assert.throws(() => validateIndex(index(["MANAGE_DATA"],[{source,name_hex:"6b",value_hex:"f"}])),/Invalid operation configuration/);
});
