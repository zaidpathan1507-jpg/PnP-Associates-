import { useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { Upload } from 'lucide-react';
import { useSession } from '../auth/Session';
import { Button } from './ui';
import { SCREENSHOT_ACCEPT, queueDashboardFiles } from '../lib/screenshotPicker';

export default function ScreenshotUploadAction() {
  const input = useRef<HTMLInputElement>(null);
  const { user } = useSession();
  const navigate = useNavigate();

  return <div className="assessor-upload-action">
    <input type="file" ref={input} accept={SCREENSHOT_ACCEPT} multiple hidden onChange={event => {
      const files = event.currentTarget.files;
      if (!user || !files?.length) return;
      queueDashboardFiles(user.id, files);
      event.currentTarget.value = '';
      navigate('/zed-surveillance/upload');
    }} />
    <Button className="assessor-primary-upload" type="button" onClick={() => input.current?.click()}>
      <Upload size={20} aria-hidden="true" /> Upload screenshot
    </Button>
    <span>Choose from your gallery or files. PNG or JPEG, up to 5 MB.</span>
  </div>;
}
