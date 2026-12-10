import test from "node:test";
import assert from "node:assert/strict";
import {quoteArchiveText} from "../../web/archive/archive-text.mjs";
import {transactionConditionDetails} from "../../web/transaction/transaction-conditions.mjs";
import {formatInvocationArgument} from "../../web/invocation/invocation-arguments.mjs";
import {decodeInvocationResult} from "../../web/invocation/invocation-results.mjs";

test("archive previews quote controls without changing ordinary Unicode or raw bytes", () => {
  const value = "<em> café \u202e\u2066\u200b\u007f\u0085";
  const expected = '"<em> café \\u202e\\u2066\\u200b\\u007f\\u0085"';
  assert.equal(quoteArchiveText(value), expected);
  assert.equal(JSON.parse(expected), value);
  assert.equal(quoteArchiveText('a"\\\n'), '"a\\"\\\\\\n"');
  const bytes = Buffer.from(value);
  const hex = bytes.toString("hex");
  const length = bytes.length.toString(16).padStart(8,"0");
  const padded = hex + "00".repeat((4 - bytes.length % 4) % 4);
  assert.equal(Object.fromEntries(transactionConditionDetails({
    memo_xdr:"00000001" + length + padded, preconditions_xdr:"00000000"
  })).Memo, "Text: " + expected + " (hex: " + hex + ")");
  for (const [type,tag] of [["SCV_STRING","0000000e"],["SCV_SYMBOL","0000000f"]]) {
    assert.equal(formatInvocationArgument({type,hex}), type + " " + expected);
    assert.equal(decodeInvocationResult(tag + length + padded), type + " " + expected);
  }
  assert.equal(formatInvocationArgument({type:"SCV_BYTES",hex}), "SCV_BYTES 0x" + hex);
  assert.equal(decodeInvocationResult("0000000e00000001ff000000"), "SCV_STRING 0xff");
});
