# Security

## Report a problem

Please use [the private report form](https://github.com/red64llc/super-local/security/advisories/new). Do not open a public
issue for a security problem. Say what you found, how to reproduce it, and which commit you used.

Only the latest version on the default branch gets fixes.

## What matters most here

This tool rents servers with your own provider keys, so these are the problems we most want to hear about:

- a way for a key, an SSH key or a Terraform state file to end up in a log, a result file or a commit
- a way for a machine to stay on, and keep billing, without a warning
- a rented machine that accepts connections it should refuse
- a way to get past the spending limits

## Protect your keys

- Keep provider keys in environment variables on your own computer. Never put them in a file in this repository, an issue
  or a pull request.
- Use a key made only for this tool, in a separate provider project if the provider has them. Delete it when you are done.
- If a key leaks, delete it at the provider first. Removing it from a commit is not enough.
