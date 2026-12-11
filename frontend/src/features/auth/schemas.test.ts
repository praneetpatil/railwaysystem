import {
  changePasswordSchema,
  loginSchema,
  passwordRule,
  profileSchema,
  registerSchema,
  safeNext,
} from './schemas';

const valid = {
  email: 'asha@example.com',
  password: 'Kv7rail-Ticket',
  full_name: 'Asha Rao',
  mobile: '9876543210',
  gender: 'F' as const,
};

const firstError = (result: { success: boolean; error?: { issues: { message: string }[] } }) =>
  result.error?.issues[0]?.message;

describe('password rule', () => {
  it.each([
    ['short1', 'Use at least 8 characters'],
    ['onlyletters', 'Include at least one digit'],
    ['12345678', 'Include at least one letter'],
  ])('rejects %s', (pw, message) => {
    const r = passwordRule.safeParse(pw);
    expect(r.success).toBe(false);
    expect(r.error?.issues.map((i) => i.message)).toContain(message);
  });
  it('accepts letters plus digits', () =>
    expect(passwordRule.safeParse('abcdefg1').success).toBe(true));
});

describe('loginSchema', () => {
  it('needs an email and a password', () => {
    expect(loginSchema.safeParse({ email: '', password: '' }).success).toBe(false);
    expect(firstError(loginSchema.safeParse({ email: 'nope', password: 'x' }))).toBe(
      'Enter a valid email address',
    );
    expect(loginSchema.safeParse({ email: 'a@b.co', password: 'x' }).success).toBe(true);
  });
});

describe('registerSchema', () => {
  it('accepts a minimal valid form', () =>
    expect(registerSchema.safeParse(valid).success).toBe(true));

  it.each(['1234567890', '987654321', '98765432100', 'abcdefghij'])(
    'rejects mobile %s',
    (mobile) => {
      expect(registerSchema.safeParse({ ...valid, mobile }).success).toBe(false);
    },
  );

  it('requires a gender', () => {
    expect(registerSchema.safeParse({ ...valid, gender: undefined }).success).toBe(false);
  });

  it.each([
    ['AADHAAR', '123412341234', true],
    ['AADHAAR', '1234', false],
    ['PAN', 'ABCDE1234F', true],
    ['PAN', 'abcde1234f', true], // upper-cased before checking
    ['PAN', '123412341234', false],
    ['PASSPORT', 'A1234567', true],
    ['PASSPORT', '12345678', false],
    ['DL', 'KA0120110012345', true],
    ['VOTER_ID', 'AB', false],
  ])('ID proof %s %s -> %s', (id_proof_type, id_proof_no, ok) => {
    expect(registerSchema.safeParse({ ...valid, id_proof_type, id_proof_no }).success).toBe(ok);
  });

  it('wants type and number together', () => {
    const noNumber = registerSchema.safeParse({ ...valid, id_proof_type: 'PAN', id_proof_no: '' });
    expect(noNumber.error?.issues[0]?.path).toEqual(['id_proof_no']);
    const noType = registerSchema.safeParse({
      ...valid,
      id_proof_type: '',
      id_proof_no: 'ABCDE1234F',
    });
    expect(noType.error?.issues[0]?.path).toEqual(['id_proof_type']);
    expect(registerSchema.safeParse({ ...valid, id_proof_type: '', id_proof_no: '' }).success).toBe(
      true,
    );
  });
});

describe('profileSchema', () => {
  it('lets the ID number stay empty (keep what is on file)', () => {
    expect(
      profileSchema.safeParse({
        full_name: 'Asha',
        mobile: '9876543210',
        gender: 'F',
        id_proof_type: 'PAN',
        id_proof_no: '',
      }).success,
    ).toBe(true);
    expect(
      profileSchema.safeParse({
        full_name: 'Asha',
        mobile: '9876543210',
        gender: 'F',
        id_proof_type: 'PAN',
        id_proof_no: 'bad',
      }).success,
    ).toBe(false);
  });
});

describe('changePasswordSchema', () => {
  it('checks the rule and the confirmation', () => {
    expect(
      changePasswordSchema.safeParse({
        old_password: 'x',
        new_password: 'Newpass123',
        confirm: 'Newpass123',
      }).success,
    ).toBe(true);
    const mismatch = changePasswordSchema.safeParse({
      old_password: 'x',
      new_password: 'Newpass123',
      confirm: 'Other123',
    });
    expect(mismatch.error?.issues[0]?.path).toEqual(['confirm']);
    expect(
      changePasswordSchema.safeParse({ old_password: 'x', new_password: 'weak', confirm: 'weak' })
        .success,
    ).toBe(false);
  });
});

describe('safeNext', () => {
  it.each([
    ['/search?from=SBC', '/search?from=SBC'],
    ['/', '/'],
    ['https://evil.example', '/'],
    ['//evil.example', '/'],
    ['/\\evil', '/'],
    ['', '/'],
    [null, '/'],
  ])('%s -> %s', (raw, expected) => expect(safeNext(raw)).toBe(expected));
});
