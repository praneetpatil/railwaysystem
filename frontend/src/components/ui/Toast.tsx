import { Toaster as Sonner, toast } from 'sonner';
import { useTheme } from '@/lib/theme';

/** App-wide toast host (sonner), themed with the current light / dark setting. */
export function Toaster() {
  const { theme } = useTheme();
  return <Sonner theme={theme} position="top-center" closeButton richColors />;
}

/** Toast on every server result: success, error, info or warning. */
export const notify = {
  success: (message: string) => toast.success(message),
  error: (message: string) => toast.error(message),
  info: (message: string) => toast.info(message),
  warning: (message: string) => toast.warning(message),
};
