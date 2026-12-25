# How configurations are compared

This is a draft, and [comments are welcome](https://github.com/red64llc/super-local/issues). The report does not cover all of
it yet: see [what the tool measures today](how-it-works.md#what-is-measured).

There is no overall score. A hospital and a startup would weigh these rows differently, so each configuration gets one
column and each criterion one row.

| Criterion | How | What a reader sees |
|---|---|---|
| Cost | Calculated | Dollars per month at 10,000, 100,000 and 1 million replies, money needed up front, and the volume where it beats a hosted service |
| Speed | Measured | Seconds until the answer starts and until the reply is complete, with one user |
| Load | Measured | The most simultaneous requests served while staying within the speed limits below |
| Recovery | Measured | Minutes from no machine to a working service |
| Data security | Judged | Who is able to read the data, and six checks |
| Sovereignty | Judged | Country of the servers, and country of the company that controls them |
| Lock-in | Judged | Five checks on moving to another provider, engine or model |
| Complexity | Judged | What your team has to look after, from 1 to 5, plus the hours it took |

## Cost

A hosted service costs more with every reply. A machine costs the same busy or idle. So we compare them at the same number
of standard replies a month: 1,000 tokens in and 500 out, about 750 and 375 words.

- **Hosted service:** replies × price per reply
- **Rented machine:** hours switched on × hourly price, plus storage
- **Bought machine:** (price + setup) ÷ 36 months, plus electricity and support. The 36 months are our assumption.

Staff time is shown in hours, so that you can apply your own rate. Prices carry the date they were read.

## Speed and load

A load step passes when at least 95% of requests get their first token within 3 seconds, and the following tokens in 80 ms
or less on average. The two limits are the ones
[MLPerf sets for gpt-oss-120b](https://mlcommons.org/2026/03/mlperf-inference-gpt-oss) in its server test. MLPerf requires
99% of requests to pass. We use 95% because our tests are shorter, and one slow request would otherwise decide the result.

Simultaneous requests are not the same as employees. One request at a time can serve several people who read and type in
between.

## The four judged criteria

Every answer is yes, no or unknown, and needs a link or a test that someone else can check. An unknown is never shown as a pass.

**Data security.** First, who is able to read prompts and documents:

- **A:** only your own team. The machine is on your premises.
- **B:** the provider could, but its contract or policy forbids it. This covers rented machines.
- **C:** the provider handles your text as part of the service. This covers hosted AI services.

Then six checks:

1. The model can be reached only through a login or private connection.
2. Traffic is encrypted.
3. Disks are encrypted, and you hold the key.
4. The model server cannot send data out to the internet.
5. You control what is logged and for how long.
6. The provider holds a current ISO 27001 or SOC 2 certificate. For your own premises, your company does.

**Sovereignty.** There are two cases: a US company that uses a US provider, and a European company that uses a European
provider. For each, are the servers in that region, and is the company that runs them, including its parent, based there?
Both must be yes. A US provider's Paris region passes the first and fails the second for a European company.

Our tests at Runpod use its US data centers when a machine is free there, and its other locations when not. The report shows
where each test really ran, and answers from that.

**Lock-in.**

1. Can you download the model and run it elsewhere?
2. Does its license allow commercial use without a separate agreement?
3. Do your applications connect through a widely used format, so that only an address changes?
4. Has the same configuration been started at a second provider?
5. Can you leave within a month without a penalty?

**Complexity.**

| Level | What your team looks after |
|---|---|
| 1 | Nothing but an account and a key |
| 2 | The model and its server software |
| 3 | Level 2, plus the operating system and its security updates |
| 4 | Level 3, plus the hardware, power and spare parts |
| 5 | Several machines working together |

## Model quality is not tested

This project does not test whether a model is good enough for your work. Try it on your own tasks first.

The public page shows how strong others found a model, so that you can weigh it against cost and speed:

- **At least as strong as:** pick a domain and a model you know. Setups whose model is clearly weaker are hidden. A model
  stays when its margin of error reaches the level, or when nobody has scored it yet.
- **Strength:** how many of 100 votes the model would win against Claude Opus 5.6, when people compare two answers without
  names. 50 is a tie. The share follows from the gap between two Arena scores: 1 ÷ (1 + 10^(gap ÷ 400)). Agents and
  general ability have no votes, so they show the public score itself.
- **Cost for strength:** dollars a month for 100,000 replies, divided by those votes. Claude Opus 5.6 costs $1,400 ÷ 50
  votes = $28 per vote. Lower is better.

We don't divide by a raw score, because its zero is arbitrary: moving it would change which model wins. Agents and general
ability therefore have no cost for strength. The number favors cheap and weak models, so set the least strength first.

The scores are for the full model, mostly with reasoning on. Our runs switch reasoning off or keep it low, and often use a
4-bit or 8-bit file. How much weaker that makes a model is unknown, so expect less than its score.
