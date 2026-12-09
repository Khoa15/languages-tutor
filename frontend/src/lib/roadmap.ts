import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import type { RoadmapSnapshot } from './types'

export function useRoadmap() {
  return useQuery({
    queryKey: ['roadmap', 'en'],
    queryFn: () => api<RoadmapSnapshot>('/me/roadmaps/en'),
    // While the Planner is working, poll every 5 s (fallback if a push event is missed)
    refetchInterval: (q) => (q.state.data?.status === 'pending' ? 5000 : false),
  })
}

export const ACTIVITY_LABEL: Record<string, string> = {
  lesson: 'Bài học',
  conversation: 'Nhập vai',
  quiz: 'Kiểm tra nhanh',
  reading: 'Đọc hiểu',
}
