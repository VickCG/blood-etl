export class Refusal extends Error {
  readonly code: string;

  constructor(code: string) {
    super(code);
    this.code = code;
  }
}

export function codeOf(error: unknown): string {
  return error instanceof Refusal ? error.code : 'E_ADAPTER';
}
