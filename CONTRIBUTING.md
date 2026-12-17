# How to help

Thank you for your interest in Pahest.

- **Report a problem or propose an idea:** open an [issue](https://github.com/pahest/pahest/issues/new/choose). For a large change, open an issue before you write the code.
- **Change the code or the documents:** send a pull request. Read [AGENTS.md](AGENTS.md) first: it has the rules and a map of the code.

## Keep your data private

Sessions are private, and issues and pull requests are public.

- Do not paste text from your sessions.
- Read all output before you paste it. Replace your user name with `you`, so that your home folder is `/Users/you`.
- Do not add files from your sessions or backups to a pull request. Invent the data for a test.
- Look at each screenshot before you add it.

## Set up and test

You need Python 3.9 or later and `git`. Pahest has no dependencies.

```sh
git clone https://github.com/YOUR-NAME/pahest.git
cd pahest
python3 -m unittest discover -s tests -t tests
./pahest
```

The tests use a temporary home folder. They never read your real sessions.
