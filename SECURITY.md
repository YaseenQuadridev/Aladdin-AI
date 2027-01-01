# Security policy

## Report a problem

Please do not describe a security problem in a public issue. Use **Report a vulnerability** on the Security tab of this repository. If that button is missing, open an issue that only asks for a private contact, without any details.

A useful report says what you did, what happened, what you expected, and which commit you used. Please use made-up data.

## Supported version

Aladdin is in active development. Only the latest commit on `main` receives fixes.

## Of special interest

- Anything that leaves the computer without the approval that Aladdin promises
- Text on a web page or in a window that makes computer control skip a question
- A way for the model or for speech to start a web search or computer control
- Words of the user that end up on disk or in the activity log
- A way into the locked memory, documents or tools

## Known limits

- Computer control recognises risky buttons by their names and addresses. Such a list is never complete.
- The activity log is an ordinary file. It does not prove that nobody changed it.
- Programs that already run under the same Windows account are outside what Aladdin can protect against.
