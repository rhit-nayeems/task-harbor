import { createRoot } from 'react-dom/client';
import { HarborPage } from './components/harbor/page';
import './styles.css';
import './site.css';

const appRoot = import.meta.hot?.data.root ?? createRoot(document.getElementById('root')!);
if (import.meta.hot) import.meta.hot.data.root = appRoot;
appRoot.render(<HarborPage />);
