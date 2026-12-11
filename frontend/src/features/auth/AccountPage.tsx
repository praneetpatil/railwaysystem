import { zodResolver } from '@hookform/resolvers/zod';
import { useForm, type Path } from 'react-hook-form';
import { useNavigate } from 'react-router-dom';
import { authApi } from '@/api/auth';
import type { ApiError } from '@/api/errors';
import type { ProfileUpdate } from '@/api/types';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { DatePicker } from '@/components/ui/DatePicker';
import { Input } from '@/components/ui/Input';
import { Select } from '@/components/ui/Select';
import { notify } from '@/components/ui/Toast';
import {
  changePasswordSchema,
  GENDERS,
  ID_PROOF_TYPES,
  profileSchema,
  type ChangePasswordValues,
  type ProfileValues,
} from './schemas';
import { useAuth } from './useAuth';

function ProfileForm() {
  const { user, setUser } = useAuth();
  const {
    register,
    handleSubmit,
    setError,
    reset,
    formState: { errors, isSubmitting, isDirty },
  } = useForm<ProfileValues>({
    resolver: zodResolver(profileSchema),
    mode: 'onBlur',
    defaultValues: {
      full_name: user?.full_name ?? '',
      mobile: user?.mobile ?? '',
      gender: (user?.gender as ProfileValues['gender']) ?? 'M',
      date_of_birth: user?.date_of_birth ?? '',
      id_proof_type: (user?.id_proof_type as ProfileValues['id_proof_type']) ?? '',
      id_proof_no: '',
    },
  });

  const onSubmit = handleSubmit(async (v) => {
    const body: ProfileUpdate = {
      full_name: v.full_name.trim(),
      mobile: v.mobile,
      gender: v.gender,
    };
    if (v.date_of_birth) body.date_of_birth = v.date_of_birth;
    if (v.id_proof_type && v.id_proof_no) {
      body.id_proof_type = v.id_proof_type;
      body.id_proof_no = v.id_proof_no.toUpperCase().replace(/\s/g, '');
    }
    try {
      const updated = await authApi.updateMe(body);
      setUser(updated);
      reset({
        ...v,
        id_proof_no: '',
        id_proof_type: (updated.id_proof_type as ProfileValues['id_proof_type']) ?? '',
      });
      notify.success('Profile updated.');
    } catch (err) {
      const e = err as ApiError;
      for (const [field, messages] of Object.entries(e.fieldErrors)) {
        setError(field as Path<ProfileValues>, { message: messages.join(' ') });
      }
      notify.error(
        Object.keys(e.fieldErrors).length ? 'Please fix the highlighted fields.' : e.message,
      );
    }
  });

  if (!user) return null;
  return (
    <Card>
      <h2 className="text-h2">Profile</h2>
      <dl className="mt-3 grid gap-1 text-small sm:grid-cols-2">
        <div>
          <dt className="text-text-muted">Email</dt>
          <dd>{user.email}</dd>
        </div>
        <div>
          <dt className="text-text-muted">Role</dt>
          <dd>
            <Badge variant="info">{user.role}</Badge>
          </dd>
        </div>
        {user.id_proof_no && (
          <div>
            <dt className="text-text-muted">ID on file</dt>
            <dd className="font-mono">{user.id_proof_no}</dd>
          </div>
        )}
      </dl>
      <form onSubmit={onSubmit} noValidate className="mt-6 grid gap-4 sm:grid-cols-2">
        <Input
          label="Full name"
          required
          error={errors.full_name?.message}
          {...register('full_name')}
        />
        <Input
          label="Mobile number"
          type="tel"
          inputMode="numeric"
          required
          error={errors.mobile?.message}
          {...register('mobile')}
        />
        <Select
          label="Gender"
          options={GENDERS.map((g) => ({ value: g.value, label: g.label }))}
          error={errors.gender?.message}
          {...register('gender')}
        />
        <DatePicker
          label="Date of birth"
          maxDaysAhead={0}
          error={errors.date_of_birth?.message}
          {...register('date_of_birth')}
        />
        <Select
          label="ID type"
          options={[
            { value: '', label: 'Keep current' },
            ...ID_PROOF_TYPES.map((t) => ({ value: t, label: t.replace('_', ' ') })),
          ]}
          error={errors.id_proof_type?.message}
          {...register('id_proof_type')}
        />
        <Input
          label="New ID number"
          hint="Leave blank to keep the ID on file"
          autoCapitalize="characters"
          error={errors.id_proof_no?.message}
          {...register('id_proof_no')}
        />
        <div className="sm:col-span-2">
          <Button type="submit" loading={isSubmitting} disabled={!isDirty}>
            Save changes
          </Button>
        </div>
      </form>
    </Card>
  );
}

function PasswordForm() {
  const { logout } = useAuth();
  const navigate = useNavigate();
  const {
    register,
    handleSubmit,
    setError,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<ChangePasswordValues>({
    resolver: zodResolver(changePasswordSchema),
    mode: 'onBlur',
  });

  const onSubmit = handleSubmit(async (v) => {
    try {
      await authApi.changePassword({ old_password: v.old_password, new_password: v.new_password });
      reset();
      notify.success('Password changed. Please log in again.');
      await logout(); // the server revoked every session
      navigate('/login', { replace: true });
    } catch (err) {
      const e = err as ApiError;
      const fields = e.fieldErrors;
      if (fields['new_password'])
        setError('new_password', { message: fields['new_password'].join(' ') });
      else
        setError('old_password', {
          message: e.code === 'WRONG_PASSWORD' ? 'Current password is incorrect' : e.message,
        });
      notify.error(e.message);
    }
  });

  return (
    <Card>
      <h2 className="text-h2">Change password</h2>
      <form onSubmit={onSubmit} noValidate className="mt-4 flex max-w-md flex-col gap-4">
        <Input
          label="Current password"
          type="password"
          autoComplete="current-password"
          required
          error={errors.old_password?.message}
          {...register('old_password')}
        />
        <Input
          label="New password"
          type="password"
          autoComplete="new-password"
          required
          hint="At least 8 characters with a letter and a digit"
          error={errors.new_password?.message}
          {...register('new_password')}
        />
        <Input
          label="Repeat new password"
          type="password"
          autoComplete="new-password"
          required
          error={errors.confirm?.message}
          {...register('confirm')}
        />
        <Button type="submit" loading={isSubmitting}>
          Change password
        </Button>
      </form>
    </Card>
  );
}

export function AccountPage() {
  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-6">
      <h1 className="text-h1">Your account</h1>
      <ProfileForm />
      <PasswordForm />
    </div>
  );
}
