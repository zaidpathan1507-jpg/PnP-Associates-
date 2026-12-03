const workDate = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeZone: 'UTC' });
export const formatWorkDate = (date: string) => workDate.format(new Date(date));
const localDate = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeZone: 'Asia/Kolkata' });
export const formatAssignmentDate = (date: string) => localDate.format(new Date(date));
