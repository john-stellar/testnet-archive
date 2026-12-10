import test from "node:test";
import assert from "node:assert/strict";
import {validateIndex} from "../../web/search/search.mjs";
import {formatInvocationArgument, invocationArgumentSummary} from "../../web/invocation/invocation-arguments.mjs";

const hash = "ab".repeat(32);
const address = "CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABSC4";
const source = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF";
const type = "INVOKE_HOST_FUNCTION";
const index = (args, count = args?.length) => ({schema:"stellar-testnet-search-v1",
  reset_date:"2025-06-18",source_uri:"source",artifact_sha256:hash,
  ledgers:[{sequence:2,transaction_hashes:[hash],transaction_operations:{[hash]:[type]},
    transaction_operation_host_functions:{[hash]:[{source,kind:"HOST_FUNCTION_TYPE_INVOKE_CONTRACT",
      target:address,target_type:"SC_ADDRESS_TYPE_CONTRACT",function_hex:"6d696e74",authorization_count:0,
      argument_count:count,arguments:args}]}}]});
const number = {type:"SCV_I256",value:String(-(2n**255n))};
const string = {type:"SCV_STRING",hex:"3c696d673e"};
const bytes = {type:"SCV_BYTES",hex:"00ff"};
const nested = {type:"SCV_VEC",value:[number,{type:"SCV_MAP",value:[
  {key:{type:"SCV_ADDRESS",value:address},value:string}]}]};

test("exact values, typed map keys, raw bytes, and previews remain readable", () => {
  const large = {type:"SCV_BYTES",xdr_bytes:524,sha256:hash};
  const args = [nested,bytes,large,{type:"SCV_SYMBOL",hex:"ff"},
    {type:"SCV_ERROR",xdr_hex:"000000020000000000000001"}];
  assert.doesNotThrow(()=>validateIndex(index(args)));
  const summary = invocationArgumentSummary(args.length,args);
  assert.match(summary,new RegExp(number.value));
  assert.match(summary,/SCV_MAP \{SCV_ADDRESS C.*: SCV_STRING "<img>"\}/);
  assert.match(summary,/Argument 1: SCV_BYTES 0x00ff/);
  assert.match(summary,/oversized XDR: 524 bytes; SHA-256:/);
  assert.match(summary,/SCV_SYMBOL 0xff/);
  assert.match(summary,/SCV_ERROR XDR 0x00000002/);
  assert.equal(invocationArgumentSummary(0,[]),"No arguments");
  assert.match(invocationArgumentSummary(1,undefined),/values unavailable/);
  const preview = Array.from({length:16},()=>({type:"SCV_VOID",value:null}));
  assert.doesNotThrow(()=>validateIndex(index(preview,20)));
  assert.match(invocationArgumentSummary(20,preview),/Showing 16 of 20/);
  assert.equal(formatInvocationArgument({type:"SCV_VEC",value:null}),"SCV_VEC null");
});

test("reject malformed argument previews and mismatches in validated indexes", () => {
  for (const row of [{type:"SCV_U64",value:"18446744073709551616"},
    {type:"SCV_I256",value:String(2n**255n)},{type:"SCV_U32",value:1},
    {type:"SCV_BOOL",value:"false"},{type:"SCV_STRING",hex:"f"},
    {type:"SCV_ADDRESS",value:"Cinvalid"},{type:"SCV_MAP",value:[{key:number}]},
    {type:"SCV_BYTES",xdr_bytes:512,sha256:hash},{type:"SCV_BOOL",xdr_hex:"00000001"},
    {type:"SCV_VOID",value:null,extra:true}]) {
    assert.throws(()=>validateIndex(index([row])),/Invalid operation host functions/);
  }
  assert.throws(()=>validateIndex(index([],1)),/Invalid operation host functions/);
  let deep = {type:"SCV_VEC",value:[]};
  for (let i=0;i<13;i++) deep = {type:"SCV_VEC",value:[deep]};
  assert.throws(()=>validateIndex(index([deep])),/Invalid operation host functions/);
});
