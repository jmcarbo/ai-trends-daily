// Strict CLI parsing: unknown options and missing values are errors, so a
// typo such as --dryrun can never silently publish.
export class UsageError extends Error {}

export function parseOptions(argv, start, spec) {
  const flags = new Set(spec.flags ?? []);
  const values = new Set(spec.values ?? []);
  const options = {};

  for (let i = start; i < argv.length; i += 1) {
    const token = argv[i];
    if (!token.startsWith('--')) {
      throw new UsageError(`unexpected argument: ${token}`);
    }
    const body = token.slice(2);
    const equals = body.indexOf('=');
    const name = equals === -1 ? body : body.slice(0, equals);
    const inline = equals === -1 ? undefined : body.slice(equals + 1);

    if (Object.hasOwn(options, name)) {
      throw new UsageError(`duplicate option --${name}`);
    }
    if (flags.has(name)) {
      if (inline !== undefined) throw new UsageError(`--${name} does not take a value`);
      options[name] = true;
      continue;
    }
    if (values.has(name)) {
      const fromNext = inline === undefined;
      let value = inline;
      if (fromNext) {
        value = argv[i + 1];
        i += 1;
      }
      if (value === undefined || value === '' || (fromNext && value.startsWith('-') && !/^-\d+$/.test(value))) {
        throw new UsageError(`--${name} needs a value`);
      }
      options[name] = value;
      continue;
    }
    throw new UsageError(`unknown option --${name}`);
  }
  return options;
}

export function parseCommand(argv, specs) {
  const command = argv[2];
  const spec = specs[command];
  if (!spec) throw new UsageError(`unknown command: ${command ?? '(none)'}`);
  return { command, options: parseOptions(argv, 3, spec) };
}
